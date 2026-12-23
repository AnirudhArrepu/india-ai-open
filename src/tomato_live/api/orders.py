from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request

from tomato_live.core.auth import current_user, require_role
from tomato_live.models.entities import User
from tomato_live.schemas.orders import OrderInput, OrderOutput
from tomato_live.services import orders

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("", response_model=OrderOutput, status_code=201)
async def create_order(body: OrderInput, request: Request,
                       key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
                       user: User = Depends(require_role("customer"))):
    async with request.app.state.resources.sessions.begin() as session:
        return await orders.create_order(session, user, body, key)


@router.get("/{order_id}", response_model=OrderOutput)
async def get_order(order_id: UUID, request: Request, user: User = Depends(current_user)):
    async with request.app.state.resources.sessions() as session:
        return await orders.get_order(session, user, order_id)
