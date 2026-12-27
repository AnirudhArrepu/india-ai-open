"""Conservative two-order batching using one restaurant and nearby drop-offs."""
from itertools import permutations
from sqlalchemy import select

from tomato_live.core.config import settings
from tomato_live.models.entities import Order, OrderAssignment, Restaurant
from tomato_live.services.tracking import distance_km


def plan(orders, restaurant, preserve_order=False):
    if not orders or len(orders) > 2:
        return None
    origin = (restaurant.lat, restaurant.lng)
    direct = {str(o.id): distance_km(*origin, o.delivery_lat, o.delivery_lng) for o in orders}
    best = None
    sequences = [orders] if preserve_order else permutations(sorted(orders, key=lambda o: str(o.id)))
    for sequence in sequences:
        previous, distance, stops, feasible = origin, 0.0, [], True
        for index, order in enumerate(sequence):
            distance += distance_km(*previous, order.delivery_lat, order.delivery_lng)
            minutes = distance / settings.route_speed_kmh * 60 + index * settings.route_service_minutes
            added = minutes - direct[str(order.id)] / settings.route_speed_kmh * 60
            feasible = feasible and added <= settings.batch_max_added_minutes
            stops.append({"order_id": str(order.id), "lat": order.delivery_lat, "lng": order.delivery_lng,
                          "position": index + 1, "minutes_from_pickup": round(minutes, 2),
                          "added_minutes": round(max(0, added), 2)})
            previous = (order.delivery_lat, order.delivery_lng)
        if (feasible or preserve_order) and (best is None or distance < best["combined_km"]):
            best = {"combined_km": distance, "separate_km": sum(direct.values()), "stops": stops}
    if best is None:
        return None
    best["saved_km"] = round(best["separate_km"] - best["combined_km"], 3)
    best["combined_km"] = round(best["combined_km"], 3)
    best["separate_km"] = round(best["separate_km"], 3)
    best["pickup"] = {"lat": restaurant.lat, "lng": restaurant.lng}
    best["estimate_method"] = "straight_line_constant_speed"
    best["explanation"] = ("Shared pickup; planned delivery sequence." if preserve_order
                           else "Shared pickup; shortest sequence within each customer's added-time limit.")
    return best


async def active_orders(session, rider_id):
    return (await session.scalars(select(Order).join(OrderAssignment, OrderAssignment.order_id == Order.id)
        .where(OrderAssignment.rider_id == rider_id, OrderAssignment.active.is_(True)))).all()


async def compatible(session, rider_id, order):
    active = await active_orders(session, rider_id)
    if not active:
        return True
    if not settings.batching_enabled or len(active) >= 2:
        return False
    other = active[0]
    eligible = (other.restaurant_id == order.restaurant_id and other.status == "READY"
            and distance_km(other.delivery_lat, other.delivery_lng, order.delivery_lat, order.delivery_lng)
            <= settings.batch_max_detour_km)
    if not eligible:
        return False
    restaurant = await session.get(Restaurant, order.restaurant_id)
    return plan([other, order], restaurant) is not None
