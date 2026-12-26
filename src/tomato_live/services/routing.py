"""Conservative two-order batching using one restaurant and nearby drop-offs."""
from sqlalchemy import select

from tomato_live.core.config import settings
from tomato_live.models.entities import Order, OrderAssignment
from tomato_live.services.tracking import distance_km


async def compatible(session, rider_id, order):
    active = (await session.scalars(select(Order).join(OrderAssignment, OrderAssignment.order_id == Order.id)
        .where(OrderAssignment.rider_id == rider_id, OrderAssignment.active.is_(True)))).all()
    if not active:
        return True
    if not settings.batching_enabled or len(active) >= 2:
        return False
    other = active[0]
    return (other.restaurant_id == order.restaurant_id and other.status == "READY"
            and distance_km(other.delivery_lat, other.delivery_lng, order.delivery_lat, order.delivery_lng)
            <= settings.batch_max_detour_km)
