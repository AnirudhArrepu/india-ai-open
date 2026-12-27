import os
from datetime import timedelta

import pytest
from sqlalchemy import delete, select

from test_dispatch_limits import seeded as seeded
from tomato_live.core.config import settings
from tomato_live.models.entities import Order, Restaurant, RiderOffer, User
from tomato_live.services.dispatch import offer_order, utcnow
from tomato_live.services.location import SEEN, update_location
from tomato_live.services.surge import measure_pressure

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="requires PostgreSQL and Redis")


@pytest.mark.parametrize("scenario", ["balanced", "no_supply", "stale", "disabled", "pending"])
async def test_local_pressure(seeded, monkeypatch, scenario):
    resources, _, rider, orders, offers = seeded
    monkeypatch.setattr(settings, "surge_enabled", scenario != "disabled")
    async with resources.sessions.begin() as session:
        for offer in offers:
            record = await session.get(RiderOffer, offer.id)
            record.expires_at = utcnow() - timedelta(seconds=1)
        second = await session.get(Order, orders[1].id)
        if scenario != "pending":
            second.status = "PLACED"
        else:
            record.expires_at = utcnow() + timedelta(seconds=30)
    if scenario != "no_supply":
        await update_location(resources.redis, rider.id, 1, 1)
    if scenario == "stale":
        await resources.redis.zadd(SEEN, {str(rider.id): utcnow().timestamp()-61})
    async with resources.sessions() as session:
        restaurant = await session.get(Restaurant, orders[0].restaurant_id)
        pressure = await measure_pressure(session, resources.redis, restaurant)
    assert pressure.demand_orders == 1
    expected = scenario in {"no_supply", "stale", "pending"}
    assert pressure.surge_active is expected
    assert pressure.search_radius_km == (10 if expected else 5)
    if scenario == "pending":
        assert pressure.pending_offer_slots == 1


async def test_surge_reaches_farther_rider_and_records_reason(seeded, monkeypatch):
    resources, _, rider, orders, offers = seeded
    monkeypatch.setattr(settings, "surge_enabled", True)
    async with resources.sessions.begin() as session:
        for offer in offers:
            record = await session.get(RiderOffer, offer.id)
            record.expires_at = utcnow() - timedelta(seconds=1)
            record.created_at = utcnow() - timedelta(minutes=3)
    await update_location(resources.redis, rider.id, 1.07, 1)
    await offer_order(resources, orders[0].id)
    async with resources.sessions() as session:
        result = await session.scalar(select(RiderOffer).where(
            RiderOffer.order_id == orders[0].id, RiderOffer.status == "PENDING"))
        assert result is not None
        assert result.rider_id == rider.id
        assert result.dispatch_context["surge_active"] is True
        assert result.dispatch_context["effective_slots"] == 0
        assert result.dispatch_context["search_radius_km"] == 10


async def test_radius_is_capped(seeded, monkeypatch):
    resources, _, _, orders, offers = seeded
    monkeypatch.setattr(settings, "surge_expansion_factor", 5)
    monkeypatch.setattr(settings, "surge_max_radius_km", 8)
    async with resources.sessions.begin() as session:
        for offer in offers:
            record = await session.get(RiderOffer, offer.id)
            record.expires_at = utcnow() - timedelta(seconds=1)
    async with resources.sessions() as session:
        restaurant = await session.get(Restaurant, orders[0].restaurant_id)
        pressure = await measure_pressure(session, resources.redis, restaurant)
    assert pressure.search_radius_km == 8


async def test_remote_backlog_does_not_trigger_local_surge(seeded):
    resources, users, rider, orders, offers = seeded
    async with resources.sessions.begin() as session:
        for offer in offers:
            record = await session.get(RiderOffer, offer.id)
            record.expires_at = utcnow() - timedelta(seconds=1)
        remote_user = User(role="restaurant")
        session.add(remote_user)
        await session.flush()
        remote = Restaurant(user_id=remote_user.id, name="Remote hotspot", lat=40, lng=40)
        session.add(remote)
        await session.flush()
        second = await session.get(Order, orders[1].id)
        second.restaurant_id = remote.id
        session.add_all([Order(customer_id=users[0].id, restaurant_id=remote.id, total=1,
            delivery_lat=40, delivery_lng=40, status="READY") for _ in range(20)])
    try:
        await update_location(resources.redis, rider.id, 1, 1)
        async with resources.sessions() as session:
            restaurant = await session.get(Restaurant, orders[0].restaurant_id)
            pressure = await measure_pressure(session, resources.redis, restaurant)
        assert pressure.demand_orders == 1
        assert pressure.surge_active is False
        assert pressure.search_radius_km == 5
    finally:
        async with resources.sessions.begin() as session:
            second = await session.get(Order, orders[1].id)
            second.restaurant_id = orders[0].restaurant_id
            await session.flush()
            await session.execute(delete(Order).where(Order.restaurant_id == remote.id))
            await session.execute(delete(Restaurant).where(Restaurant.id == remote.id))
            await session.execute(delete(User).where(User.id == remote_user.id))
