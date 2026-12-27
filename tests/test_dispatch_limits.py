import asyncio
import os
from datetime import timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, func, select

from tomato_live.core.config import Settings
from tomato_live.core.resources import Resources
from tomato_live.models.entities import Order, OrderAssignment, Restaurant, Rider, RiderOffer, User
from tomato_live.services.dispatch import accept_offer, utcnow
from tomato_live.services.location import GEO, SEEN, location, nearby, update_location

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="requires PostgreSQL and Redis")


@pytest.fixture
async def seeded():
    resources = Resources(Settings(database_url=os.environ["TEST_DATABASE_URL"]))
    async with resources.sessions.begin() as session:
        users = [User(role=role) for role in ("customer", "restaurant", "rider")]
        session.add_all(users)
        await session.flush()
        restaurant = Restaurant(user_id=users[1].id, name="Limits", lat=1, lng=1)
        rider = Rider(user_id=users[2].id, capacity=1)
        session.add_all([restaurant, rider])
        await session.flush()
        orders = [Order(customer_id=users[0].id, restaurant_id=restaurant.id, total=1,
                        delivery_lat=1, delivery_lng=1, status="READY") for _ in range(2)]
        session.add_all(orders)
        await session.flush()
        offers = [RiderOffer(order_id=o.id, rider_id=rider.id, expires_at=utcnow()+timedelta(seconds=30)) for o in orders]
        session.add_all(offers)
        await session.flush()
    try:
        yield resources, users, rider, orders, offers
    finally:
        async with resources.sessions.begin() as session:
            for model in (RiderOffer, OrderAssignment):
                await session.execute(delete(model).where(model.order_id.in_([o.id for o in orders])))
            await session.execute(delete(Order).where(Order.id.in_([o.id for o in orders])))
            await session.execute(delete(Rider).where(Rider.id == rider.id))
            await session.execute(delete(Restaurant).where(Restaurant.id == restaurant.id))
            await session.execute(delete(User).where(User.id.in_([u.id for u in users])))
        await resources.redis.zrem(GEO, str(rider.id))
        await resources.redis.zrem(SEEN, str(rider.id))
        await resources.close()


async def test_capacity_race(seeded):
    resources, users, rider, orders, offers = seeded
    async def attempt(offer):
        try:
            async with resources.sessions.begin() as session:
                await accept_offer(session, users[2].id, rider.id, offer.id)
            return True
        except HTTPException as exc:
            assert exc.status_code == 409
            return False
    assert sum(await asyncio.gather(*(attempt(o) for o in offers))) == 1
    async with resources.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(OrderAssignment).where(
            OrderAssignment.rider_id == rider.id, OrderAssignment.active.is_(True))) == 1


async def test_expired_offer(seeded):
    resources, users, rider, _, offers = seeded
    async with resources.sessions.begin() as session:
        offer = await session.get(RiderOffer, offers[0].id)
        offer.expires_at = utcnow() - timedelta(seconds=1)
    with pytest.raises(HTTPException) as error:
        async with resources.sessions.begin() as session:
            await accept_offer(session, users[2].id, rider.id, offers[0].id)
    assert error.value.status_code == 409


async def test_stale_gps_is_excluded(seeded):
    resources, _, rider, _, _ = seeded
    await update_location(resources.redis, rider.id, 1, 1)
    assert rider.id in await nearby(resources.redis, 1, 1)
    import time
    await resources.redis.zadd(SEEN, {str(rider.id): time.time() - 61})
    assert rider.id not in await nearby(resources.redis, 1, 1)
    assert await location(resources.redis, rider.id) is None
