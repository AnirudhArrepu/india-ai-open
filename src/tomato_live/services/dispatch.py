from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select

from tomato_live.models.entities import Order, OrderAssignment, Restaurant, Rider, RiderOffer
from tomato_live.services.location import nearby
from tomato_live.services.routing import compatible
from tomato_live.core.config import settings


def utcnow():
    return datetime.now(timezone.utc)


async def offer_order(resources, order_id: UUID):
    async with resources.sessions.begin() as session:
        order = await session.scalar(select(Order).where(Order.id == order_id).with_for_update())
        if order is None or order.status != "READY":
            return
        if await session.scalar(select(OrderAssignment.id).where(OrderAssignment.order_id == order_id)):
            return
        now = utcnow()
        pending = await session.scalar(select(RiderOffer).where(RiderOffer.order_id == order_id, RiderOffer.status == "PENDING"))
        if pending:
            if pending.expires_at > now:
                return
            pending.status = "EXPIRED"
            await session.flush()
        restaurant = await session.get(Restaurant, order.restaurant_id)
        # Widen search under backlog, preserving nearest-first ranking.
        backlog = await session.scalar(select(func.count()).select_from(Order).where(Order.status == "READY"))
        radius = settings.dispatch_radius_km * (2 if backlog > 100 else 1)
        candidates = await nearby(resources.redis, restaurant.lat, restaurant.lng, radius_km=radius)
        recent = set((await session.scalars(select(RiderOffer.rider_id).where(
            RiderOffer.order_id == order_id, RiderOffer.created_at > now - timedelta(minutes=2)))).all())
        for rider_id in candidates:
            if rider_id in recent:
                continue
            rider = await session.get(Rider, rider_id)
            if rider is None:
                continue
            used = await session.scalar(select(func.count()).select_from(OrderAssignment).where(
                OrderAssignment.rider_id == rider_id, OrderAssignment.active.is_(True)))
            if used < rider.capacity and await compatible(session, rider_id, order):
                session.add(RiderOffer(order_id=order_id, rider_id=rider_id, expires_at=now + timedelta(seconds=30)))
                return


async def accept_offer(session, user_id: UUID, rider_id: UUID, offer_id: UUID):
    # Lock order before rider everywhere that changes assignments.
    offer = await session.scalar(select(RiderOffer).where(RiderOffer.id == offer_id, RiderOffer.rider_id == rider_id))
    if offer is None:
        raise HTTPException(404, "Offer not found")
    order = await session.scalar(select(Order).where(Order.id == offer.order_id).with_for_update())
    rider = await session.scalar(select(Rider).where(Rider.id == rider_id, Rider.user_id == user_id).with_for_update())
    if rider is None:
        raise HTTPException(404, "Rider not found")
    await session.refresh(offer)
    existing = await session.scalar(select(OrderAssignment).where(OrderAssignment.order_id == order.id))
    if existing and existing.rider_id == rider_id and offer.status == "ACCEPTED":
        return {"order_id": order.id, "rider_id": rider_id}
    if order.status != "READY" or existing or offer.status != "PENDING" or offer.expires_at <= utcnow():
        raise HTTPException(409, "Offer is no longer available")
    used = await session.scalar(select(func.count()).select_from(OrderAssignment).where(
        OrderAssignment.rider_id == rider_id, OrderAssignment.active.is_(True)))
    if used >= rider.capacity:
        raise HTTPException(409, "Rider capacity exhausted")
    if not await compatible(session, rider_id, order):
        raise HTTPException(409, "Order is incompatible with the rider's active route")
    offer.status = "ACCEPTED"
    session.add(OrderAssignment(order_id=order.id, rider_id=rider_id))
    await session.flush()
    return {"order_id": order.id, "rider_id": rider_id}
