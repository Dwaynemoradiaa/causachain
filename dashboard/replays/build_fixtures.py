"""Rebuild the three simulated order-processing investigations, using only the standard library.

Run this directly with Python 3.10+. --check verifies that the JSON files exactly
match the generator. All operation times, outcomes and IDs are synthetic.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path


@dataclass(frozen=True)
class Scenario:
    slug: str
    name: str
    target: str
    description: str
    phase_names: tuple[str, ...]


SCENARIOS = (
    Scenario(
        "sms-delay", "SMS delivery latency", "sms-service",
        "Simulated checkout requests still confirm while SMS delivery stalls. Compare the "
        "notification branch with the healthy payment branch in the same order.",
        ("Baseline", "SMS queues build", "Slow deliveries and timeouts", "Queue drains", "Recovered"),
    ),
    Scenario(
        "payment-errors", "Payment gateway errors", "payment-service",
        "A simulated bank outage returns 503 from the payment service. Follow the error "
        "back to checkout and compare it with a successful payment during the same period.",
        ("Baseline", "Bank errors begin", "Payment errors peak", "Bank recovers", "Recovered"),
    ),
    Scenario(
        "inventory-delay", "Slow inventory reservations", "inventory-service",
        "In this simulated workload, the restaurant waits for its configured inventory "
        "dependency. Successful orders slow down while stock reservations hold up checkout.",
        ("Baseline", "Stock reservations slow", "Reservation backlog", "Backlog clears", "Recovered"),
    ),
)

BASE_TIME = datetime(2026, 12, 1, 13, 0, tzinfo=timezone.utc)
PHASE_OFFSETS = (0, 270, 330, 555, 650)
REQUESTS_PER_MINUTE = (4, 6, 5, 6, 7, 8, 9, 9, 8, 7, 6, 5)
SERVICES = {
    "api-gateway", "auth-service", "user-service", "order-service", "payment-service",
    "restaurant-service", "inventory-service", "notification-service", "sms-service",
    "delivery-service", "location-service",
}


def identifier(seed: str, length: int) -> str:
    return hashlib.sha256(seed.encode("ascii")).hexdigest()[:length]


def incident_intensity(second: float) -> float:
    if second < 270 or second >= 650:
        return 0.0
    if second < 330:
        return (second - 270) / 60
    if second < 555:
        return min(1.0, 0.9 + 0.12 * math.sin(second / 14))
    return (650 - second) / 95


class TraceBuilder:
    def __init__(self, trace_id: str, rng: random.Random):
        self.trace_id = trace_id
        self.rng = rng
        self.spans = []

    def add(self, service, operation, duration, *, children=(), status=200):
        """Lay sequential child calls into their parent's interval; return its local subtree."""
        branches = []
        index = len(self.spans)
        span = {
            "id": identifier(f"{self.trace_id}/{index}", 16),
            "parent": None, "service": service, "operation": operation,
            "offset": 0, "duration": duration, "error": status is None or status >= 400,
            "status": status,
        }
        self.spans.append(span)
        cursor = self.rng.randint(2, 8)
        for first, descendants in children:
            first["parent"] = span["id"]
            for child in descendants:
                child["offset"] += cursor
            branches.extend(descendants)
            cursor += first["duration"] + self.rng.randint(2, 8)
        if branches:
            span["duration"] = cursor + duration
        return span, [span, *branches]


def simulate_trace(scenario, ordinal, second, epoch, rng):
    trace_id = identifier(f"{scenario.slug}/{ordinal}", 32)
    tree = TraceBuilder(trace_id, rng)
    # Read-only traffic remains independent of the three faults.
    if ordinal % 12 in (2, 9):
        request = "GET /restaurants"
        restaurant = tree.add("restaurant-service", request, rng.randint(14, 46))
        root, spans = tree.add("api-gateway", request, rng.randint(4, 15), children=[restaurant])
    elif ordinal % 13 == 3:
        request = "GET /order/{order_id}"
        order = tree.add("order-service", "GET /orders/{order_id}", rng.randint(8, 20))
        root, spans = tree.add("api-gateway", request, rng.randint(4, 10), children=[order])
    else:
        request = "POST /order"
        root, spans = simulate_checkout(tree, scenario, ordinal, incident_intensity(second))
    return {
        "id": trace_id, "start": epoch + round(second * 1000), "duration": root["duration"],
        "operation": request, "error": root["error"], "spans": spans,
    }


def simulate_checkout(tree, scenario, ordinal, intensity):
    rng = tree.rng
    user = tree.add("user-service", "GET /users/{user_id}", rng.randint(4, 19))
    auth = tree.add("auth-service", "POST /auth/verify", rng.randint(3, 11), children=[user])

    bank_fault = scenario.slug == "payment-errors" and intensity > 0
    bank_unavailable = bank_fault and rng.random() < 0.64 * intensity
    payment_ms = rng.randint(24, 90) + (int(intensity * rng.randint(60, 170)) if bank_fault else 0)
    payment = tree.add("payment-service", "POST /payments/charge", payment_ms,
                       status=503 if bank_unavailable else 200)
    children = [payment]
    if not bank_unavailable:
        inventory_ms = rng.randint(8, 35)
        if scenario.slug == "inventory-delay":
            inventory_ms += round(intensity * rng.randint(920, 1850))
        inventory = tree.add("inventory-service", "POST /inventory/reserve", inventory_ms)
        restaurant = tree.add("restaurant-service", "POST /restaurants/{restaurant_id}/accept",
                              rng.randint(5, 21), children=[inventory])

        sms_ms = rng.randint(19, 74)
        sms_status = 200
        if scenario.slug == "sms-delay" and intensity > 0:
            sms_ms += round(intensity * rng.randint(530, 1750))
            if intensity >= 0.7 and ordinal % 8 == 0:
                # Modeled SMS attempt ends at the notifier's six-second read deadline.
                # No HTTP response was received; the exception fails the /notify/sms route.
                sms_status, sms_ms = None, 6000
            elif intensity >= 0.6 and ordinal % 9 == 0:
                # The original notifier reports this HTTP failure in the response body.
                sms_status = 503
        sms = tree.add("sms-service", "POST /sms/send", sms_ms, status=sms_status)
        notifier = tree.add("notification-service", "POST /notify/sms", rng.randint(5, 18),
                            children=[sms], status=500 if sms_status is None else 200)
        location = tree.add("location-service", "GET /locations/{restaurant_id}", rng.randint(7, 25))
        delivery = tree.add("delivery-service", "POST /delivery/assign", rng.randint(9, 33),
                            children=[location])
        children.extend([restaurant, notifier, delivery])
    # POST /orders stops at payment rejection, but its notification is best effort.
    order_status = 502 if bank_unavailable else 200
    order = tree.add("order-service", "POST /orders", rng.randint(6, 20), children=children,
                     status=order_status)
    return tree.add("api-gateway", "POST /order", rng.randint(5, 20), children=[auth, order],
                    status=order_status)


def generate(scenario: Scenario, index: int) -> dict:
    rng = random.Random(712901 + index)
    epoch = int((BASE_TIME + timedelta(hours=index)).timestamp() * 1000)
    traces = []
    for minute, count in enumerate(REQUESTS_PER_MINUTE):
        for position in range(count):
            tick = minute * 60 + (position + rng.uniform(.15, .72)) * 60 / count
            traces.append(simulate_trace(scenario, len(traces), tick, epoch, rng))
    return {
        "id": scenario.slug, "title": scenario.name, "description": scenario.description,
        "target": scenario.target, "start": epoch, "durationSec": 720, "focusSec": 480,
        "phases": [{"at": at, "label": label} for at, label in zip(PHASE_OFFSETS, scenario.phase_names)],
        "traces": traces,
    }


def validate(payload: dict) -> None:
    traces = payload["traces"]
    starts = [t["start"] for t in traces]
    assert starts == sorted(set(starts))
    assert len({t["id"] for t in traces}) == len(traces) == sum(REQUESTS_PER_MINUTE)
    deadline = payload["start"] + payload["durationSec"] * 1000
    covered = set()
    outcomes = Counter()
    for trace in traces:
        assert payload["start"] <= trace["start"] < trace["start"] + trace["duration"] <= deadline
        spans = trace["spans"]
        by_id = {span["id"]: span for span in spans}
        assert len(by_id) == len(spans)
        roots = [span for span in spans if span["parent"] is None]
        assert len(roots) == 1
        root = roots[0]
        assert root["offset"] == 0 and root["duration"] == trace["duration"]
        assert root["error"] == trace["error"] and root["operation"] == trace["operation"]
        assert len(trace["id"]) == 32 and int(trace["id"], 16) > 0
        for span in spans:
            covered.add(span["service"])
            assert len(span["id"]) == 16 and int(span["id"], 16) > 0
            assert span["duration"] > 0 and span["offset"] >= 0
            assert span["error"] == (span["status"] is None or span["status"] >= 400)
            if span["parent"] is not None:
                parent = by_id[span["parent"]]
                assert parent["offset"] <= span["offset"]
                assert span["offset"] + span["duration"] <= parent["offset"] + parent["duration"]
            if span["service"] == payload["target"]:
                outcomes[span["status"]] += 1
        if payload["id"] == "payment-errors" and trace["error"]:
            assert {s["service"] for s in spans}.isdisjoint({"restaurant-service", "sms-service"})
    assert covered == SERVICES
    if payload["id"] == "sms-delay":
        assert 0 < outcomes[None] < outcomes[200] and outcomes[503] > 0
    if payload["id"] == "payment-errors":
        assert outcomes[503] > 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    directory = Path(__file__).resolve().parent
    for index, scenario in enumerate(SCENARIOS):
        payload = generate(scenario, index)
        validate(payload)
        data = (json.dumps(payload, ensure_ascii=True, separators=(",", ":")) + "\n").encode()
        output = directory / f"{scenario.slug}.json"
        if args.check:
            if output.read_bytes() != data:
                raise SystemExit(f"{output.name} differs from the deterministic generator")
        else:
            output.write_bytes(data)
        spans = sum(len(t["spans"]) for t in payload["traces"])
        print(f"{output.name} — {len(payload['traces'])} traces, {spans} spans, {len(data):,} bytes")


if __name__ == "__main__":
    main()
