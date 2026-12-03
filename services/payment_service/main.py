import os, uuid, random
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
tracer = trace.get_tracer("payment-service")

app = FastAPI(title="Payment Service")
FastAPIInstrumentor.instrument_app(app)

BANK_FAIL_RATE = float(os.getenv("BANK_FAIL_RATE", "0.0"))
payments_db: dict = {}

class ChargeRequest(BaseModel):
    order_id: str
    amount: float
    user_id: str

@app.get("/health")
async def health():
    return {"status": "ok", "service": "payment-service"}

@app.post("/payments/charge")
async def charge(req: ChargeRequest):
    with tracer.start_as_current_span("payment.charge") as span:
        span.set_attribute("payment.amount", req.amount)
        span.set_attribute("payment.order_id", req.order_id)

        # Simulate bank API call
        if random.random() < BANK_FAIL_RATE:
            span.set_attribute("error", True)
            raise HTTPException(503, "Bank API unavailable")

        payment_id = f"PAY-{uuid.uuid4().hex[:8].upper()}"
        payments_db[payment_id] = {
            "id": payment_id,
            "order_id": req.order_id,
            "amount": req.amount,
            "status": "captured"
        }
        return {"payment_id": payment_id, "status": "captured", "amount": req.amount}

@app.get("/payments/{payment_id}")
async def get_payment(payment_id: str):
    if payment_id not in payments_db:
        raise HTTPException(404, "Payment not found")
    return payments_db[payment_id]

@app.post("/payments/refund")
async def refund(payment_id: str):
    return {"payment_id": payment_id, "status": "refunded"}
