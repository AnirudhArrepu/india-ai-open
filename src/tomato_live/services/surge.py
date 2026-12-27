"""Restaurant-centered demand and supply estimates for bounded search expansion."""
import math
from datetime import datetime, timezone
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import func, select

from tomato_live.core.config import settings
from tomato_live.models.entities import Order, OrderAssignment, Restaurant, Rider, RiderOffer
from tomato_live.services.location import nearby
from tomato_live.services.tracking import distance_km


class Pressure(BaseModel):
    restaurant_id: UUID
    demand_orders: int
    fresh_riders: int
    available_slots: int
    pending_offer_slots: int
    effective_slots: int
    demand_per_slot: float | None
    shortage: bool
    surge_active: bool
    base_radius_km: float
    search_radius_km: float
    reason: str


async def measure_pressure(session, redis, restaurant: Restaurant) -> Pressure:
    radius = settings.dispatch_radius_km
    # Bounding box narrows SQL reads; haversine below excludes its corners.
    lat_delta = radius / 110
    lng_delta = min(180, radius / (110 * max(.001, math.cos(math.radians(restaurant.lat)))))
    lng_offset = func.abs(Restaurant.lng - restaurant.lng)
    rows = (await session.execute(select(Restaurant.lat, Restaurant.lng, func.count(Order.id))
        .join(Order, Order.restaurant_id == Restaurant.id)
        .where(Order.status == "READY",
               ~select(OrderAssignment.id).where(OrderAssignment.order_id == Order.id).exists(),
               ~select(RiderOffer.id).where(RiderOffer.order_id == Order.id,
                   RiderOffer.status == "PENDING",
                   RiderOffer.expires_at > datetime.now(timezone.utc)).exists(),
               Restaurant.lat.between(restaurant.lat-lat_delta, restaurant.lat+lat_delta),
               func.least(lng_offset, 360-lng_offset) <= lng_delta)
        .group_by(Restaurant.id))).all()
    demand = sum(count for lat, lng, count in rows
                 if distance_km(restaurant.lat, restaurant.lng, lat, lng) <= radius)
    candidates = await nearby(redis, restaurant.lat, restaurant.lng, radius_km=radius)
    available = reserved = fresh = 0
    if candidates:
        active_counts = select(OrderAssignment.rider_id.label("rider_id"),
                               func.count().label("used"),
                               func.bool_or((Order.status != "READY") | (Order.restaurant_id != restaurant.id)).label("incompatible")
            ).join(Order, Order.id == OrderAssignment.order_id).where(
                OrderAssignment.active.is_(True), OrderAssignment.rider_id.in_(candidates)
            ).group_by(OrderAssignment.rider_id).subquery()
        pending_counts = select(RiderOffer.rider_id.label("rider_id"), func.count().label("pending")).where(
            RiderOffer.rider_id.in_(candidates), RiderOffer.status == "PENDING",
            RiderOffer.expires_at > datetime.now(timezone.utc)
        ).group_by(RiderOffer.rider_id).subquery()
        supply = (await session.execute(select(Rider.capacity, active_counts.c.used,
                active_counts.c.incompatible, pending_counts.c.pending)
            .outerjoin(active_counts, active_counts.c.rider_id == Rider.id)
            .outerjoin(pending_counts, pending_counts.c.rider_id == Rider.id)
            .where(Rider.id.in_(candidates)))).all()
        fresh = len(supply)
        for capacity, used, incompatible, pending in supply:
            limit = min(capacity, 2) if settings.batching_enabled else 1
            slots = 0 if incompatible else max(0, limit - (used or 0))
            available += slots
            reserved += min(slots, pending or 0)
    effective = available - reserved
    ratio = demand / effective if effective else None
    shortage = demand > 0 and (effective == 0 or ratio >= settings.surge_pressure_threshold)
    active = settings.surge_enabled and shortage
    search_radius = min(settings.surge_max_radius_km, radius * settings.surge_expansion_factor) if active else radius
    return Pressure(restaurant_id=restaurant.id, demand_orders=demand, fresh_riders=fresh,
        available_slots=available, pending_offer_slots=reserved, effective_slots=effective,
        demand_per_slot=round(ratio, 3) if ratio is not None else None, shortage=shortage,
        surge_active=active, base_radius_km=radius, search_radius_km=search_radius,
        reason="local_capacity_shortage" if active else ("surge_disabled" if not settings.surge_enabled else "local_capacity_sufficient"))
