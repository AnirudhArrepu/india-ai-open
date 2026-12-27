import hashlib
import hmac
import re
import time

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from tomato_live.core.config import settings
from tomato_live.models.entities import Payment, PaymentEvent
from tomato_live.schemas.orders import PaymentWebhook


def verify_signature(raw: bytes, header: str | None) -> None:
    invalid = HTTPException(401, "Invalid webhook signature")
    try:
        parts = [part.strip().split("=", 1) for part in (header or "").split(",")]
        if len(parts) != 2 or any(len(part) != 2 for part in parts):
            raise ValueError
        fields = dict(parts)
        timestamp = int(fields["t"])
        signature = fields["v1"]
    except (ValueError, KeyError):
        raise invalid
    if not re.fullmatch(r"[0-9a-f]{64}", signature) or abs(time.time() - timestamp) > settings.webhook_tolerance_seconds:
        raise invalid
    expected = hmac.new(settings.payment_webhook_secret.encode(), fields["t"].encode() + b"." + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise invalid


async def process_payment(session, event: PaymentWebhook) -> dict:
    if event.type != "payment.succeeded":
        raise HTTPException(422, "Unsupported payment event")
    payment = await session.scalar(select(Payment).where(Payment.order_id == event.data.order_id).with_for_update())
    if payment is None:
        raise HTTPException(404, "Payment not found")
    if payment.amount != event.data.amount:
        raise HTTPException(409, "Payment amount mismatch")
    # The unique provider ID also protects against concurrent deliveries.
    from uuid import uuid4

    inserted = await session.scalar(
        insert(PaymentEvent).values(id=uuid4(), provider_event_id=event.id, payment_id=payment.id)
        .on_conflict_do_nothing(index_elements=["provider_event_id"]).returning(PaymentEvent.id)
    )
    if inserted is None:
        previous = await session.scalar(select(PaymentEvent).where(PaymentEvent.provider_event_id == event.id))
        if previous.payment_id != payment.id:
            raise HTTPException(409, "Payment event ID already used")
        raise HTTPException(409, "Payment event already processed")
    payment.status = "SUCCEEDED"
    return {"received": True, "duplicate": False}
