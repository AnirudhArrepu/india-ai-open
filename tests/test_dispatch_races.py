"""PostgreSQL concurrency test. Enable with TEST_DATABASE_URL and a migrated test DB."""
import asyncio
import os
from datetime import timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select, func

from tomato_live.core.config import Settings
from tomato_live.core.resources import Resources
from tomato_live.models.entities import Order, OrderAssignment, Restaurant, Rider, RiderOffer, User
from tomato_live.services.dispatch import accept_offer, utcnow

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="requires dedicated migrated PostgreSQL test DB")


@pytest.mark.asyncio
async def test_parallel_accepts_never_double_assign():
    settings = Settings(database_url=os.environ["TEST_DATABASE_URL"])
    resources = Resources(settings)
    async with resources.sessions.begin() as session:
        customer, ru, du = User(role="customer"), User(role="restaurant"), User(role="rider")
        session.add_all([customer, ru, du])
        await session.flush()
        restaurant = Restaurant(user_id=ru.id, name="race test", lat=0, lng=0)
        rider = Rider(user_id=du.id, capacity=2)
        session.add_all([restaurant, rider])
        await session.flush()
        order = Order(customer_id=customer.id, restaurant_id=restaurant.id, total=1,
                      delivery_lat=0, delivery_lng=0, status="READY")
        session.add(order)
        await session.flush()
        offer = RiderOffer(order_id=order.id, rider_id=rider.id, status="PENDING",
                           expires_at=utcnow() + timedelta(seconds=30))
        session.add(offer)
        await session.flush()
        ids = (du.id, rider.id, offer.id, order.id, customer.id, ru.id)

    async def attempt():
        try:
            async with resources.sessions.begin() as session:
                await accept_offer(session, ids[0], ids[1], ids[2])
            return True
        except HTTPException:
            return False

    try:
        results = await asyncio.gather(attempt(), attempt())
        # Retries of the same accepted offer are deliberately idempotent.
        assert all(results)
        async with resources.sessions() as session:
            count = await session.scalar(select(func.count()).select_from(OrderAssignment)
                .where(OrderAssignment.order_id == ids[3]))
            assert count == 1
    finally:
        async with resources.sessions.begin() as session:
            await session.execute(delete(RiderOffer).where(RiderOffer.order_id == ids[3]))
            await session.execute(delete(OrderAssignment).where(OrderAssignment.order_id == ids[3]))
            await session.execute(delete(Order).where(Order.id == ids[3]))
            await session.execute(delete(Rider).where(Rider.id == ids[1]))
            await session.execute(delete(Restaurant).where(Restaurant.user_id == ids[5]))
            await session.execute(delete(User).where(User.id.in_([ids[0], ids[4], ids[5]])))
        await resources.close()
