import hashlib
import json
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select

from tomato_live.models.entities import (
    IdempotencyKey, MenuItem, Order, OrderAssignment, OrderItem, Payment,
    Restaurant, Rider, User,
)
from tomato_live.schemas.orders import OrderInput, OrderOutput


async def serialize_order(session, order: Order) -> OrderOutput:
    payment = await session.scalar(select(Payment).where(Payment.order_id == order.id))
    return OrderOutput(id=order.id, restaurant_id=order.restaurant_id, customer_id=order.customer_id,
                       status=order.status, total=order.total, payment_status=payment.status if payment else "PENDING")


async def create_order(session, user: User, body: OrderInput, key: str) -> OrderOutput:
    # Serialize retries for this customer, including simultaneous requests.
    await session.execute(select(User.id).where(User.id == user.id).with_for_update())
    canonical = body.model_dump(mode="json")
    canonical["items"].sort(key=lambda item: item["menu_item_id"])
    digest = hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    existing = await session.scalar(select(IdempotencyKey).where(IdempotencyKey.user_id == user.id, IdempotencyKey.key == key))
    if existing:
        if existing.request_hash != digest:
            raise HTTPException(409, "Idempotency key used with a different request")
        return await serialize_order(session, await session.get(Order, existing.order_id))
    restaurant = await session.get(Restaurant, body.restaurant_id)
    if restaurant is None:
        raise HTTPException(404, "Restaurant not found")
    ids = [item.menu_item_id for item in body.items]
    rows = (await session.scalars(select(MenuItem).where(MenuItem.id.in_(ids), MenuItem.restaurant_id == body.restaurant_id))).all()
    menu = {item.id: item for item in rows}
    if len(menu) != len(ids):
        raise HTTPException(422, "Menu items must belong to the restaurant")
    total = sum(menu[item.menu_item_id].price * item.quantity for item in body.items)
    if total >= 10**10:
        raise HTTPException(422, "Order total exceeds limit")
    order = Order(customer_id=user.id, restaurant_id=body.restaurant_id, total=total,
                  delivery_lat=body.delivery_lat, delivery_lng=body.delivery_lng)
    session.add(order)
    await session.flush()
    for item in body.items:
        product = menu[item.menu_item_id]
        session.add(OrderItem(order_id=order.id, menu_item_id=product.id, name_snapshot=product.name,
                              unit_price=product.price, quantity=item.quantity))
    session.add(Payment(order_id=order.id, amount=total))
    session.add(IdempotencyKey(user_id=user.id, key=key, request_hash=digest, order_id=order.id))
    await session.flush()
    return await serialize_order(session, order)


async def get_order(session, user: User, order_id: UUID) -> OrderOutput:
    order = await session.get(Order, order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    allowed = user.role == "admin" or (user.role == "customer" and order.customer_id == user.id)
    if user.role == "restaurant":
        allowed = bool(await session.scalar(select(Restaurant.id).where(Restaurant.id == order.restaurant_id, Restaurant.user_id == user.id)))
    if user.role == "rider":
        allowed = bool(await session.scalar(select(OrderAssignment.id).join(Rider, Rider.id == OrderAssignment.rider_id)
                                            .where(OrderAssignment.order_id == order.id, Rider.user_id == user.id)))
    if not allowed:
        raise HTTPException(404, "Order not found")
    return await serialize_order(session, order)
