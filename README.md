# CausaChain Incident Studio

CausaChain follows a food order across eleven services. Start from a checkout symptom, inspect the service that looks responsible, and open the individual request behind that finding. You can use the same dashboard with a simulated incident or with traces from the local food-delivery stack.

## Open the replay on Windows

1. Right-click the downloaded ZIP, choose **Extract All**, and open the extracted **CausaChain-Incident-Studio** folder.
2. Double-click **Start CausaChain.cmd**. Windows can display this as **Start CausaChain**. The launcher uses an installed Python 3 interpreter and opens your browser. Keep the terminal open while using the local demo.
3. Click **Open investigation**, then **Open evidence trace**, then the **SMS** row. In the featured trace, checkout succeeds while the SMS span runs for six seconds without an HTTP response.

The replay needs Python 3.9 or newer for the local launcher. It uses the standard library and the files in this folder. On macOS or Linux, run `python3 launch.py`. On Windows, you can also run `py -3 launch.py` and copy the local address printed in the terminal. Press Ctrl+C there to stop the local server.

## Explore the studio

| Workspace | What you can do |
| --- | --- |
| Overview | Choose a measurement window, check trace P95 and span errors, and open an incident. |
| Service map | Follow request flow across checkout. Solid connections were observed in the window. Dashed connections describe configured dependencies that had no samples. Select a node for measurements and related traces. |
| Trace explorer | Search a trace ID, route or service. Filter failures at checkout or errors inside any span. Select two requests to compare service times. Open a trace to inspect the waterfall, HTTP result and parent of each span. |
| Incidents | Open the evidence trace, acknowledge or resolve a case, add timeline notes and export a Markdown report. Recovery in telemetry and the responder’s case status are recorded independently. |
| Replay lab | Pick a scenario, play at 1× to 16×, seek by time or jump to a phase. The view uses only requests completed by the selected cursor. The address preserves the scenario and timestamp. |
| Evidence ledger | Review case evidence and export reports. Live cases can also show an optional, confirmed Sepolia registry receipt. |
| Ask the evidence | Ask about checkout failures, errors, freshness or the suspected service. Answers link back to measured traces or cases and run locally. |

The three bundled 12-minute workloads contain **240 synthetic traces and 1,989 server spans**. SMS delivery illustrates successful checkout with downstream timeouts. Payment failure illustrates a bank error reaching checkout. Inventory delay illustrates slow orders with successful HTTP responses. Replay notes and triage are stored in the current browser. The motion control and system reduced-motion preference govern the animated service map.

## Run live collection with Docker

Install Docker Desktop or Docker Engine with Compose. Open a terminal in the folder containing `docker-compose.yml`.

1. Start the application services, Jaeger, Redis, the collector, the API and the dashboard.

   ```sh
   docker compose up --build -d
   ```

2. Open the dashboard at **http://localhost:3000**. Use the source selector in the top bar to choose **Live collector**.
3. In a second terminal in the same folder, run the traffic generator. The default sends checkout and restaurant requests to the local gateway. On Windows run `py -3 load_test.py`; on macOS or Linux run `python3 load_test.py`. Leave it running to build a baseline. The collector polls every 15 seconds.
4. Open **Trace explorer** to inspect received requests. Jaeger's own trace view is at **http://localhost:16686**. The engine API documentation is at **http://localhost:9000/docs**. Gateway docs are at **http://localhost:8000/docs**.
5. Use Ctrl+C in the traffic terminal. To stop the stack, run `docker compose down`. The named incident volume is kept for the next start.

To exercise a payment failure in your own local stack, let traffic run for at least three minutes first. Add a line `BANK_FAIL_RATE=0.5` to a file named `.env` beside the Compose file, then run `docker compose up -d payment-service`. The payment simulator now declines about half its requests. Set it back to `0.0` and run the same command to watch recovery. The SMS mock also reads `SMS_FAIL_RATE` and `SMS_LATENCY_MS` from Compose.

## How live investigations work

The gateway calls authentication and orders. Orders call payments, restaurants, notifications and delivery. Those services call users, inventory, SMS and location where applicable. FastAPI and HTTPX instrumentation carries the trace context across the service boundaries. The collector resolves Jaeger process IDs, follows references through client and internal spans, and counts each handled server span once. Health checks are excluded.

The collector compares a rolling 90-second window to the preceding baseline. A service needs at least three samples. An error rate of at least 10%, or a mean latency increase of at least 2.5 baseline standard deviations with a 10 ms minimum deviation, flags it for examination. The engine follows the observed call graph to rank downstream candidates and attach a concrete trace. This is a diagnostic heuristic. Concurrent independent faults and incomplete traces can produce ambiguous candidates.

One collector writes a SQLite WAL database on a named local volume. Two API worker processes read from it and handle triage. Set `CC_API_WORKERS` to size the API on that host. Redis holds a five-minute latest-finding cache. The API reads the durable store when serving investigations. A collector outage is visible alongside the last successful poll. No samples is a separate state.

| Bound | Default behavior |
| --- | --- |
| Live capture | Up to three concurrent Jaeger requests and 120 results per service query. The UI marks capped or incomplete collections. |
| Overview | Up to 300 traces from 15 minutes. Time-window controls recalculate measures within that sample. |
| Trace explorer | Indexed keyset pagination across up to 50,000 traces or 24 hours, whichever limit comes first. Search and filters apply before pagination. |
| Incident evidence | A case pins its current evidence trace independently of regular trace retention. Case notes use version checks so simultaneous edits cannot silently overwrite each other. |
| Persistence | The observability database persists on one host. Order, payment and Jaeger demo data use the stack’s simulated services. Multi-host storage and authenticated public live hosting require additional deployment work. |

The services model a development checkout system. The Compose ports bind to the loopback interface. Use the bundled replay for an interview walkthrough.

## Optional registry

The Solidity source for **IncidentRegistry** and **SLAContract** is in `web3/contracts`. For a live Sepolia registry, configure `INFURA_URL`, `WALLET_PRIVATE_KEY` and `REGISTRY_CONTRACT_ADDR` on the collector. Supply these through your local environment or an ignored `.env` file. A new live incident can submit the root candidate and affected count. The legacy confidence field stores graph coverage. This implementation leaves the SLA flag false because a service-level agreement is not evaluated. The ledger shows a transaction hash only after a successful receipt. The default configuration uses no wallet. Replays never submit transactions.

## Reproduce the checks

Run the backend checks in a Python 3.11+ environment with FastAPI, Uvicorn and HTTPX installed. The full engine's Docker pins are in `causal_engine/requirements.txt`. The multi-process smoke test runs on POSIX and serves fixtures in Jaeger's HTTP response format. The frontend checks use Node 20+ only during development.

```sh
python -m unittest discover -s tests -p "test_*.py" -v
node --test tests/replays.test.mjs
python dashboard/replays/build_fixtures.py --check
python scripts/check_capacity.py
```

The capacity check writes 50,250 generated traces to a temporary database, verifies the retention boundary and checks the service index. It exercises storage on one machine. Browser metrics and the capacity check do not measure production throughput.

Inter is bundled for offline use. Its license is in `dashboard/assets/Inter-LICENSE.txt`.


## Host the replay dashboard on Render

Push this project to a GitHub repository. In Render, choose **New > Static Site**, connect that repository, and select the included `render.yaml` configuration if prompted. The blueprint sets the build command to `python3 scripts/build_render_static.py` and publishes `render-static`. If entering settings manually, use those same values and leave the root directory at the repository root. The builder copies the complete dashboard and its three replay fixtures while setting the public data source to simulated replay.

The Render static URL is intended for sharing the replay with interviewers. The live collector and its persistent incident store require a separately provisioned backend, which is outside this static site configuration.
