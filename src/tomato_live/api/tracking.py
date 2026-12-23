import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from redis.exceptions import RedisError

from tomato_live.core.auth import current_user
from tomato_live.models.entities import Order, User
from tomato_live.services.orders import get_order
from tomato_live.services.tracking import snapshot

router = APIRouter(prefix="/api/orders", tags=["tracking"])


@router.get("/{order_id}/track")
async def track(order_id: UUID, request: Request, user: User = Depends(current_user)):
    resources = request.app.state.resources
    async with resources.sessions() as session:
        await get_order(session, user, order_id)

    async def events():
        previous = None
        while not await request.is_disconnected():
            async with resources.sessions() as session:
                order = await session.get(Order, order_id)
            if order is None:
                return
            try:
                data = await snapshot(resources, order)
            except RedisError:
                data = {"order_id": str(order_id), "status": order.status, "location": None,
                        "eta_minutes": None, "tracking_unavailable": True}
            payload = json.dumps(data, separators=(",", ":"))
            if payload != previous:
                yield f"event: tracking\ndata: {payload}\n\n"
                previous = payload
            else:
                yield ": heartbeat\n\n"
            if order.status in {"DELIVERED", "CANCELLED"}:
                return
            await asyncio.sleep(2)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
