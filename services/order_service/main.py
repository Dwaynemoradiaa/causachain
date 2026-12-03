import os, uuid
import httpx
from fastapi import FastAPI, HTTPException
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
tracer = trace.get_tracer("order-service")

app = FastAPI(title="Order Service")
FastAPIInstrumentor.instrument_app(app)
HTTPXClientInstrumentor().instrument()

PAYMENT_URL      = os.getenv("PAYMENT_SERVICE_URL", "http://payment-service:8000")
RESTAURANT_URL   = os.getenv("RESTAURANT_SERVICE_URL", "http://restaurant-service:8000")
NOTIFICATION_URL = os.getenv("NOTIFICATION_SERVICE_URL", "http://notification-service:8000")
DELIVERY_URL     = os.getenv("DELIVERY_SERVICE_URL", "http://delivery-service:8000")

orders_db: dict = {}

class OrderRequest(BaseModel):
    user_id: str
    restaurant_id: str
    items: list[str]
    total: float

@app.get("/health")
async def health():
    return {"status": "ok", "service": "order-service"}

@app.post("/orders")
async def create_order(order: OrderRequest):
    order_id = str(uuid.uuid4())[:8]
    with tracer.start_as_current_span("order.create") as span:
        span.set_attribute("order.id", order_id)
        span.set_attribute("order.total", order.total)

        async with httpx.AsyncClient(timeout=8.0) as client:
            # Step 1 — charge payment
            pay = await client.post(f"{PAYMENT_URL}/payments/charge",
                json={"order_id": order_id, "amount": order.total, "user_id": order.user_id})
            if pay.status_code != 200:
                raise HTTPException(502, f"Payment failed: {pay.text}")

            # Step 2 — confirm with restaurant
            rest = await client.post(f"{RESTAURANT_URL}/restaurants/{order.restaurant_id}/accept",
                json={"order_id": order_id, "items": order.items})
            if rest.status_code != 200:
                raise HTTPException(502, f"Restaurant rejected: {rest.text}")

            # Step 3 — notify user (calls SMS internally)
            await client.post(f"{NOTIFICATION_URL}/notify/sms",
                json={"user_id": order.user_id, "message": f"Order {order_id} confirmed!"})

            # Step 4 — assign delivery
            await client.post(f"{DELIVERY_URL}/delivery/assign",
                json={"order_id": order_id, "restaurant_id": order.restaurant_id})

        orders_db[order_id] = {"id": order_id, "status": "confirmed", **order.dict()}
        return {"order_id": order_id, "status": "confirmed", "total": order.total}

@app.get("/orders/{order_id}")
async def get_order(order_id: str):
    if order_id not in orders_db:
        raise HTTPException(404, "Order not found")
    return orders_db[order_id]
