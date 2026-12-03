import os
import httpx
from fastapi import FastAPI, HTTPException, Header
from pydantic import BaseModel
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

# ── OpenTelemetry setup ──────────────────────
provider = TracerProvider()
provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer("api-gateway")

app = FastAPI(title="API Gateway", version="1.0.0")
FastAPIInstrumentor.instrument_app(app)
HTTPXClientInstrumentor().instrument()

ORDER_URL      = os.getenv("ORDER_SERVICE_URL", "http://order-service:8000")
AUTH_URL       = os.getenv("AUTH_SERVICE_URL", "http://auth-service:8000")
RESTAURANT_URL = os.getenv("RESTAURANT_SERVICE_URL", "http://restaurant-service:8000")

class OrderRequest(BaseModel):
    user_id: str
    restaurant_id: str
    items: list[str]
    total: float

# ── Routes ───────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok", "service": "api-gateway"}

@app.post("/order")
async def create_order(order: OrderRequest, authorization: str = Header(default="")):
    with tracer.start_as_current_span("gateway.create_order"):
        # Step 1 — verify token
        async with httpx.AsyncClient(timeout=5.0) as client:
            auth_resp = await client.post(f"{AUTH_URL}/auth/verify",
                                          json={"token": authorization, "user_id": order.user_id})
            if auth_resp.status_code != 200:
                raise HTTPException(401, "Unauthorized")

        # Step 2 — forward to order service
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(f"{ORDER_URL}/orders", json=order.dict())
            if resp.status_code != 200:
                raise HTTPException(resp.status_code, resp.text)
            return resp.json()

@app.get("/restaurants")
async def get_restaurants(lat: float = 19.07, lng: float = 72.87):
    with tracer.start_as_current_span("gateway.get_restaurants"):
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{RESTAURANT_URL}/restaurants",
                                    params={"lat": lat, "lng": lng})
            return resp.json()

@app.get("/order/{order_id}")
async def get_order(order_id: str):
    with tracer.start_as_current_span("gateway.get_order"):
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{ORDER_URL}/orders/{order_id}")
            return resp.json()
