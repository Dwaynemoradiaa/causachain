import os
import httpx
from fastapi import FastAPI
from pydantic import BaseModel
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

provider = TracerProvider()
provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer("notification-service")

app = FastAPI(title="Notification Service")
FastAPIInstrumentor.instrument_app(app)
HTTPXClientInstrumentor().instrument()

SMS_URL   = os.getenv("SMS_SERVICE_URL", "http://sms-service:8000")
EMAIL_URL = os.getenv("EMAIL_SERVICE_URL", "http://email-mock:8000")

class NotifyRequest(BaseModel):
    user_id: str
    message: str
    phone: str = "+91-9999999999"
    email: str = "user@example.com"

@app.get("/health")
async def health():
    return {"status": "ok", "service": "notification-service"}

@app.post("/notify/sms")
async def notify_sms(req: NotifyRequest):
    with tracer.start_as_current_span("notification.sms") as span:
        span.set_attribute("notification.user_id", req.user_id)
        async with httpx.AsyncClient(timeout=6.0) as client:
            # SMS is best-effort. Report its outcome without failing a confirmed order.
            try:
                resp = await client.post(f"{SMS_URL}/sms/send", json={
                    "user_id": req.user_id, "message": req.message, "phone": req.phone
                })
            except httpx.RequestError:
                span.set_attribute("sms.delivery_status","unavailable")
                return {"status":"failed","channel":"sms","downstream_status":None}
            span.set_attribute("sms.status_code", resp.status_code)
            return {"status": "sent" if resp.status_code == 200 else "failed",
                    "channel": "sms", "downstream_status": resp.status_code}

@app.post("/notify/email")
async def notify_email(req: NotifyRequest):
    with tracer.start_as_current_span("notification.email"):
        return {"status": "sent", "channel": "email", "to": req.email}

@app.post("/notify/push")
async def notify_push(req: NotifyRequest):
    with tracer.start_as_current_span("notification.push"):
        return {"status": "sent", "channel": "push"}
