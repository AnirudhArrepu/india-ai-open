from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select

from tomato_live.models.entities import (
    Order, OrderAssignment, OutboxEvent, Payment, Restaurant, Rider, RiderOffer, User,
)

NEXT = {
    "PLACED": {"ACCEPTED", "CANCELLED"},
    "ACCEPTED": {"READY", "CANCELLED"},
    "READY": {"PICKED_UP", "CANCELLED"},
    "PICKED_UP": {"DELIVERED"},
    "DELIVERED": set(),
    "CANCELLED": set(),
}


async def change_status(session, user: User, order_id: UUID, target: str) -> Order:
    order = await session.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if order is None:
        raise HTTPException(404, "Order not found")
    owns_restaurant = False
    owns_assignment = False
    if user.role == "restaurant":
        owns_restaurant = bool(await session.scalar(select(Restaurant.id).where(
            Restaurant.id == order.restaurant_id, Restaurant.user_id == user.id)))
    if user.role == "rider":
        owns_assignment = bool(await session.scalar(select(OrderAssignment.id)
            .join(Rider, Rider.id == OrderAssignment.rider_id)
            .where(OrderAssignment.order_id == order.id, OrderAssignment.active.is_(True), Rider.user_id == user.id)))
    allowed = (
        user.role == "admin"
        or (owns_restaurant and target in {"ACCEPTED", "READY", "CANCELLED"})
        or (owns_assignment and target in {"PICKED_UP", "DELIVERED"})
        or (user.role == "customer" and order.customer_id == user.id and target == "CANCELLED" and order.status == "PLACED")
    )
    if not allowed:
        raise HTTPException(403, "Status update not permitted")
    if target not in NEXT[order.status]:
        raise HTTPException(409, "Illegal order transition")
    if target == "ACCEPTED":
        payment = await session.scalar(select(Payment).where(Payment.order_id == order.id))
        if payment is None or payment.status != "SUCCEEDED":
            raise HTTPException(409, "Payment must succeed before acceptance")
    if target in {"PICKED_UP", "DELIVERED"}:
        assignment = await session.scalar(select(OrderAssignment).where(
            OrderAssignment.order_id == order.id, OrderAssignment.active.is_(True)))
        if assignment is None:
            raise HTTPException(409, "Active rider assignment required")
        # Serialize route changes with acceptance of another order.
        await session.execute(select(Rider.id).where(Rider.id == assignment.rider_id).with_for_update())
        if target == "DELIVERED":
            waiting_pickup = await session.scalar(select(Order.id).join(
                OrderAssignment, OrderAssignment.order_id == Order.id).where(
                OrderAssignment.rider_id == assignment.rider_id,
                OrderAssignment.active.is_(True), Order.status == "READY"))
            if waiting_pickup:
                raise HTTPException(409, "Pick up all orders in the batch before delivery")
            earlier = await session.scalar(select(OrderAssignment.id).where(
                OrderAssignment.rider_id == assignment.rider_id,
                OrderAssignment.active.is_(True),
                OrderAssignment.route_position < assignment.route_position))
            if earlier:
                raise HTTPException(409, "Complete earlier route stops first")
            assignment.active = False
    if target == "CANCELLED":
        offers = (await session.scalars(select(RiderOffer).where(
            RiderOffer.order_id == order.id, RiderOffer.status == "PENDING"))).all()
        for offer in offers:
            offer.status = "CANCELLED"
        assignment = await session.scalar(select(OrderAssignment).where(
            OrderAssignment.order_id == order.id, OrderAssignment.active.is_(True)))
        if assignment:
            assignment.active = False
    order.status = target
    if target == "READY":
        session.add(OutboxEvent(event_type="order.ready", payload={"order_id": str(order.id)}))
    await session.flush()
    return order
