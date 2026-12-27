from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select

from tomato_live.core.auth import require_role
from tomato_live.models.entities import Restaurant, RiderOffer
from tomato_live.services.surge import Pressure, measure_pressure

router = APIRouter(prefix="/api/ops", tags=["operations"],
                   dependencies=[Depends(require_role("admin"))])


@router.get("/restaurants/{restaurant_id}/pressure", response_model=Pressure)
async def restaurant_pressure(restaurant_id: UUID, request: Request):
    resources = request.app.state.resources
    async with resources.sessions() as session:
        restaurant = await session.get(Restaurant, restaurant_id)
        if restaurant is None:
            raise HTTPException(404, "Restaurant not found")
        return await measure_pressure(session, resources.redis, restaurant)


@router.get("/orders/{order_id}/dispatch")
async def dispatch_history(order_id: UUID, request: Request):
    async with request.app.state.resources.sessions() as session:
        offers = (await session.scalars(select(RiderOffer).where(RiderOffer.order_id == order_id)
            .order_by(RiderOffer.created_at.desc(), RiderOffer.id).limit(50))).all()
        return {"offers": [{"offer_id": offer.id, "rider_id": offer.rider_id,
                            "status": offer.status, "created_at": offer.created_at,
                            "pressure": offer.dispatch_context} for offer in offers]}
