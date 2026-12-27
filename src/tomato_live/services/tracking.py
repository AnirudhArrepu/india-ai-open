import math

from sqlalchemy import select

from tomato_live.models.entities import OrderAssignment, Restaurant
from tomato_live.services.location import location
from tomato_live.core.config import settings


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
        from tomato_live.models.entities import Order
        route_orders = (await session.execute(select(Order, OrderAssignment.route_position)
            .join(OrderAssignment, OrderAssignment.order_id == Order.id)
            .where(OrderAssignment.rider_id == assignment.rider_id, OrderAssignment.active.is_(True))
            .order_by(OrderAssignment.route_position))).all() if assignment else []
    gps = await location(resources.redis, assignment.rider_id) if assignment else None
    eta = None
    if gps and order.status in {"READY", "PICKED_UP"}:
        previous = (gps["lat"], gps["lng"])
        elapsed = 0
        if any(o.status == "READY" for o, _ in route_orders):
            elapsed += distance_km(*previous, restaurant.lat, restaurant.lng) / settings.route_speed_kmh * 60 + settings.route_service_minutes
            previous = (restaurant.lat, restaurant.lng)
        for stop, _ in route_orders:
            elapsed += distance_km(*previous, stop.delivery_lat, stop.delivery_lng) / settings.route_speed_kmh * 60
            if stop.id == order.id:
                eta = math.ceil(elapsed)
                break
            elapsed += settings.route_service_minutes
            previous = (stop.delivery_lat, stop.delivery_lng)
    return {"order_id": str(order.id), "status": order.status,
            "rider_id": str(assignment.rider_id) if assignment else None,
            "location": gps, "eta_minutes": eta,
            "delivery_position": assignment.route_position if assignment else None,
            "remaining_stops": len(route_orders)}
