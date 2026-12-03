import httpx
from urllib.parse import quote
from fastapi import HTTPException
import os, uuid
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

provider = TracerProvider()
provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer("delivery-service")

app = FastAPI(title="delivery-service")
FastAPIInstrumentor.instrument_app(app)
HTTPXClientInstrumentor().instrument()

@app.get("/health")
async def health():
    return {"status": "ok", "service": "delivery-service"}


@app.post("/delivery/assign")
async def process_request(payload: dict):
    target=os.getenv("LOCATION_SERVICE_URL","http://location-service:8000")
    async with httpx.AsyncClient(timeout=4.0) as client:
        try:
            result=await client.get(target + '/locations/' + quote(str(payload.get('restaurant_id', "demo")), safe=""))
            result.raise_for_status()
        except httpx.HTTPError:
            raise HTTPException(502,"Dependency request failed")
    return {"status":"ok","service":"delivery-service","id":str(uuid.uuid4())[:8]}

@app.get("/{path:path}")
async def catch_all(path: str):
    return {"status": "ok", "service": "delivery-service", "id": str(uuid.uuid4())[:8]}

@app.post("/{path:path}")
async def catch_post(path: str):
    return {"status": "ok", "service": "delivery-service", "id": str(uuid.uuid4())[:8]}
