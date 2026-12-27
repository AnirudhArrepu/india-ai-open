from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from pathlib import Path
from fastapi.responses import HTMLResponse

from tomato_live.core.auth import require_role
from tomato_live.models.entities import Rider, RiderOffer, User
from tomato_live.services.dispatch import accept_offer, utcnow
from tomato_live.services.location import update_location
from tomato_live.services.routing import active_orders, plan
from tomato_live.models.entities import Restaurant, OrderAssignment

router = APIRouter(prefix="/api/riders", tags=["riders"])


@router.get("/route-viewer", response_class=HTMLResponse, include_in_schema=False)
async def route_viewer():
    return HTMLResponse(Path(__file__).with_name("route_viewer.html").read_text(),
                        headers={"Cache-Control": "no-store"})


@router.get("/{rider_id}/route")
async def route(rider_id: UUID, request: Request, user: User = Depends(require_role("rider"))):
    async with request.app.state.resources.sessions() as session:
        await check_rider(session, rider_id, user)
        orders = await active_orders(session, rider_id)
        if not orders:
            return {"route": None}
        restaurant = await session.get(Restaurant, orders[0].restaurant_id)
        positions = dict((await session.execute(select(OrderAssignment.order_id, OrderAssignment.route_position)
            .where(OrderAssignment.rider_id == rider_id, OrderAssignment.active.is_(True)))).all())
        orders.sort(key=lambda order: positions[order.id])
        result = plan(orders, restaurant, preserve_order=True)
        for stop in result["stops"]:
            stop["position"] = positions[UUID(stop["order_id"])]
        result["pickup_required"] = any(order.status == "READY" for order in orders)
        result["polyline"] = [result["pickup"], *[{"lat": stop["lat"], "lng": stop["lng"]} for stop in result["stops"]]]
        return {"route": result}


class LocationInput(BaseModel):
    lat: Annotated[float, Field(ge=-85.05112878, le=85.05112878)]
    lng: Annotated[float, Field(ge=-180, le=180)]


async def check_rider(session, rider_id, user):
    rider = await session.scalar(select(Rider).where(Rider.id == rider_id, Rider.user_id == user.id))
    if rider is None:
        raise HTTPException(404, "Rider not found")


@router.post("/{rider_id}/location")
async def ping(rider_id: UUID, body: LocationInput, request: Request, user: User = Depends(require_role("rider"))):
    resources = request.app.state.resources
    async with resources.sessions() as session:
        await check_rider(session, rider_id, user)
    timestamp = await update_location(resources.redis, rider_id, body.lat, body.lng)
    return {"timestamp": timestamp}


@router.get("/{rider_id}/offers")
async def offers(rider_id: UUID, request: Request, user: User = Depends(require_role("rider"))):
    async with request.app.state.resources.sessions() as session:
        await check_rider(session, rider_id, user)
        rows = (await session.scalars(select(RiderOffer).where(RiderOffer.rider_id == rider_id,
            RiderOffer.status == "PENDING", RiderOffer.expires_at > utcnow()))).all()
        return {"offers": [{"offer_id": row.id, "order_id": row.order_id} for row in rows]}


@router.post("/{rider_id}/offers/{offer_id}/accept")
async def accept(rider_id: UUID, offer_id: UUID, request: Request, user: User = Depends(require_role("rider"))):
    async with request.app.state.resources.sessions.begin() as session:
        return await accept_offer(session, user.id, rider_id, offer_id)
