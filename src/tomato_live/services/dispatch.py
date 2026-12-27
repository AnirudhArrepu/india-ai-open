from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select

from tomato_live.models.entities import Order, OrderAssignment, Restaurant, Rider, RiderOffer
from tomato_live.services.location import nearby
from tomato_live.services.routing import compatible, active_orders, plan
from tomato_live.services.surge import measure_pressure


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
        pressure = await measure_pressure(session, resources.redis, restaurant)
        candidates = await nearby(resources.redis, restaurant.lat, restaurant.lng, radius_km=pressure.search_radius_km)
        recent = set((await session.scalars(select(RiderOffer.rider_id).where(
            RiderOffer.order_id == order_id, RiderOffer.created_at > now - timedelta(minutes=2)))).all())
        for rider_id in candidates:
            if rider_id in recent:
                continue
            rider = await session.scalar(select(Rider).where(Rider.id == rider_id)
                                         .with_for_update(skip_locked=True))
            if rider is None:
                continue
            used = await session.scalar(select(func.count()).select_from(OrderAssignment).where(
                OrderAssignment.rider_id == rider_id, OrderAssignment.active.is_(True)))
            outstanding = await session.scalar(select(func.count()).select_from(RiderOffer).where(
                RiderOffer.rider_id == rider_id, RiderOffer.status == "PENDING",
                RiderOffer.expires_at > now))
            if outstanding >= max(1, rider.capacity - used) * 2:
                continue
            if used < rider.capacity and await compatible(session, rider_id, order):
                session.add(RiderOffer(order_id=order_id, rider_id=rider_id,
                    expires_at=now + timedelta(seconds=30),
                    dispatch_context=pressure.model_dump(mode="json")))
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
    restaurant = await session.get(Restaurant, order.restaurant_id)
    route = plan([*(await active_orders(session, rider_id)), order], restaurant)
    for stop in route["stops"]:
        previous = await session.scalar(select(OrderAssignment).where(OrderAssignment.order_id == UUID(stop["order_id"])))
        if previous:
            previous.route_position = stop["position"]
        else:
            session.add(OrderAssignment(order_id=order.id, rider_id=rider_id, route_position=stop["position"]))
    await session.flush()
    return {"order_id": order.id, "rider_id": rider_id}
