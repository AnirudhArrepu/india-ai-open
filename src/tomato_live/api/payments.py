from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import ValidationError

from tomato_live.schemas.orders import PaymentWebhook
from tomato_live.services.payments import process_payment, verify_signature

router = APIRouter(prefix="/api/payments", tags=["payments"])


@router.post("/webhook")
async def webhook(request: Request, signature: Annotated[str | None, Header(alias="X-Signature")] = None):
    raw = await request.body()
    verify_signature(raw, signature)
    try:
        event = PaymentWebhook.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(422, "Invalid payment event")
    async with request.app.state.resources.sessions.begin() as session:
        return await process_payment(session, event)
