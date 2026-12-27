"""Render authoritative facts returned by the support lookup tool."""


def grounded_answer(data):
    parts = [f"Your order status is {data['status']}."]
    if data["status"] == "PLACED" and data["payment_status"] != "SUCCEEDED":
        parts.append("Payment has not been confirmed.")
    elif data["status"] in {"ACCEPTED", "READY", "PICKED_UP"}:
        parts.append("A rider is assigned." if data["rider_assigned"] else "A rider has not been assigned yet.")
    if data["eta_minutes"] is not None:
        parts.append(f"Estimated arrival is in {data['eta_minutes']} minutes.")
    elif data["status"] not in {"DELIVERED", "CANCELLED"}:
        parts.append("An arrival estimate is currently unavailable.")
    if data["status"] not in {"DELIVERED", "CANCELLED"}:
        parts.append("No verified cause of delay is recorded.")
    return " ".join(parts)
