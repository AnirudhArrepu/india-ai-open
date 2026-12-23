from datetime import datetime, timezone


def classify_delay(order, rider_assigned: bool) -> str:
    """Heuristic operational labels based on elapsed time since placement."""
    age_minutes = (datetime.now(timezone.utc) - order.created_at).total_seconds() / 60
    if order.status == "PLACED" and age_minutes >= 5:
        return "awaiting_restaurant_or_payment"
    if order.status == "ACCEPTED" and age_minutes >= 30:
        return "possible_preparation_delay"
    if order.status == "READY" and not rider_assigned and age_minutes >= 30:
        return "possible_dispatch_delay"
    if order.status == "PICKED_UP" and age_minutes >= 60:
        return "possible_delivery_delay"
    return "no_delay_evidence"
