import math

from sqlalchemy import select

from tomato_live.models.entities import OrderAssignment, Restaurant
from tomato_live.services.location import location


def distance_km(lat1, lng1, lat2, lng2):
    a, b = math.radians(lat1), math.radians(lat2)
    dlat, dlng = b - a, math.radians(lng2 - lng1)
    h = math.sin(dlat / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(dlng / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(h)))


async def snapshot(resources, order):
    async with resources.sessions() as session:
        assignment = await session.scalar(select(OrderAssignment).where(
            OrderAssignment.order_id == order.id, OrderAssignment.active.is_(True)))
        restaurant = await session.get(Restaurant, order.restaurant_id)
    gps = await location(resources.redis, assignment.rider_id) if assignment else None
    eta = None
    if gps and order.status in {"READY", "PICKED_UP"}:
        lat, lng = (restaurant.lat, restaurant.lng) if order.status == "READY" else (order.delivery_lat, order.delivery_lng)
        distance = distance_km(gps["lat"], gps["lng"], lat, lng)
        if order.status == "READY":
            distance += distance_km(restaurant.lat, restaurant.lng, order.delivery_lat, order.delivery_lng)
        eta = math.ceil(distance / 20 * 60) + (2 if order.status == "READY" else 0)
    return {"order_id": str(order.id), "status": order.status,
            "rider_id": str(assignment.rider_id) if assignment else None,
            "location": gps, "eta_minutes": eta}
