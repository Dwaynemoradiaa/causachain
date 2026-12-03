"""
SMS Service — Twilio Mock
━━━━━━━━━━━━━━━━━━━━━━━━
THIS is the root cause service for the demo.

Failure injection via environment variables:
  FAIL_RATE=1.0     → 100% of requests fail with 503
  FAIL_RATE=0.5     → 50% fail  (flaky service simulation)
  LATENCY_MS=2000   → adds artificial 2s delay per request

Demo command:
  docker-compose stop sms-service
  FAIL_RATE=1.0 docker-compose up -d sms-service
"""
import os, uuid, random, asyncio
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

provider = TracerProvider()
provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer("sms-service")

app = FastAPI(title="SMS Service")
FastAPIInstrumentor.instrument_app(app)

FAIL_RATE   = float(os.getenv("FAIL_RATE", "0.0"))
LATENCY_MS  = int(os.getenv("LATENCY_MS", "0"))

class SMSRequest(BaseModel):
    user_id: str
    message: str
    phone: str = "+91-9999999999"

@app.get("/health")
async def health():
    return {
        "status": "ok" if FAIL_RATE == 0 else "degraded",
        "service": "sms-service",
        "fail_rate": FAIL_RATE,
        "latency_ms": LATENCY_MS
    }

@app.post("/sms/send")
async def send_sms(payload: SMSRequest):
    with tracer.start_as_current_span("sms.send") as span:
        span.set_attribute("sms.user_id", payload.user_id)
        span.set_attribute("sms.fail_rate", FAIL_RATE)

        # Artificial latency injection
        if LATENCY_MS > 0:
            await asyncio.sleep(LATENCY_MS / 1000)

        # Failure injection — simulates Twilio rate limiting
        if random.random() < FAIL_RATE:
            span.set_attribute("error", True)
            span.set_attribute("error.type", "twilio_rate_limit")
            raise HTTPException(
                status_code=503,
                detail={
                    "error": "TwilioRateLimitError",
                    "message": "API rate limit exceeded. Retry after 60s.",
                    "code": 20429
                }
            )

        message_id = f"SM{uuid.uuid4().hex[:20].upper()}"
        return {
            "message_id": message_id,
            "status": "queued",
            "to": payload.phone,
            "body": payload.message[:20] + "..."
        }

@app.get("/sms/{message_id}/status")
async def sms_status(message_id: str):
    return {"message_id": message_id, "status": "delivered"}
