from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from openai import AsyncOpenAI, OpenAIError
from pydantic import BaseModel, Field
from redis.exceptions import RedisError

from tomato_live.core.auth import require_role
from tomato_live.core.config import settings
from tomato_live.models.entities import Order, User
from tomato_live.services.orders import get_order
from tomato_live.services.tracking import snapshot
from tomato_live.services.delays import classify_delay
from tomato_live.services.support import grounded_answer

router = APIRouter(prefix="/api/support", tags=["support"])


class AskInput(BaseModel):
    order_id: UUID
    question: Annotated[str, Field(min_length=1, max_length=1000)]


@router.post("/ask")
async def ask(body: AskInput, request: Request, user: User = Depends(require_role("customer", "admin"))):
    resources = request.app.state.resources
    # Authorize before sending any order information to the model.
    async with resources.sessions() as session:
        await get_order(session, user, body.order_id)
    if not (settings.openrouter_api_key or settings.openai_api_key):
        raise HTTPException(503, "AI support is not configured")

    async def lookup():
        async with resources.sessions() as session:
            order = await session.get(Order, body.order_id)
            result = await get_order(session, user, body.order_id)
        try:
            live = await snapshot(resources, order)
        except RedisError:
            live = {"status": result.status, "location": None, "eta_minutes": None}
        # Coordinates are unnecessary for answering support questions.
        return {"status": result.status, "payment_status": result.payment_status,
                "eta_minutes": live["eta_minutes"], "rider_assigned": bool(live.get("rider_id"))}

    tools = [{"type": "function", "function": {
        "name": "get_order_state", "description": "Get the authorized order's current status and ETA.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}}]
    messages = [
        {"role": "system", "content": "Answer using only the order tool data. Never invent status, ETA or causes of delay. If no cause is recorded say it is unknown. Keep the answer brief."},
        {"role": "user", "content": body.question},
    ]
    try:
        use_router = bool(settings.openrouter_api_key)
        model = settings.support_model
        if use_router and "/" not in model:
            model = "openai/" + model
        async with AsyncOpenAI(api_key=settings.openrouter_api_key if use_router else settings.openai_api_key,
                               base_url=settings.openrouter_base_url if use_router else None,
                               timeout=15, max_retries=1) as client:
            first = await client.chat.completions.create(model=model, messages=messages,
                tools=tools, tool_choice={"type": "function", "function": {"name": "get_order_state"}})
            message = first.choices[0].message
            if not message.tool_calls:
                raise HTTPException(502, "Support tool call missing")
            for call in message.tool_calls:
                if call.function.name != "get_order_state":
                    raise HTTPException(502, "Unknown support tool")
            data = await lookup()
    except OpenAIError:
        raise HTTPException(503, "AI support temporarily unavailable")
    result = {"answer": grounded_answer(data), "order": data}
    if user.role == "admin":
        async with resources.sessions() as session:
            order = await session.get(Order, body.order_id)
            result["delay_classification"] = classify_delay(order, data["rider_assigned"])
    return result
