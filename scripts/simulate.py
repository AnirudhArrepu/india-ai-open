"""Create orders and moving riders against a running local deployment."""
import asyncio
import hashlib
import hmac
import os
import time
import uuid
import json
import math

import httpx

BASE = os.getenv("BASE_URL", "http://localhost:8000")
SECRET = os.getenv("PAYMENT_WEBHOOK_SECRET", "whsec_aiopen_r2_test")
ORDERS = int(os.getenv("SIM_ORDERS", "200"))
RIDERS = int(os.getenv("SIM_RIDERS", "100"))
LAT = float(os.getenv("SIM_LAT", "12.9716"))
LNG = float(os.getenv("SIM_LNG", "77.5946"))


async def main():
    started = time.monotonic()
    async with httpx.AsyncClient(base_url=BASE, timeout=20) as client:
        actors = (await client.post("/api/eval/actors", json={
            "riders": RIDERS, "restaurants": 1, "customers": ORDERS,
            "near": {"lat": LAT, "lng": LNG}, "rider_capacity": 2,
        })).raise_for_status().json()
        restaurant = actors["restaurants"][0]
        restaurant_headers = {"Authorization": f"Bearer {restaurant['token']}"}
        item = (await client.post(f"/api/restaurants/{restaurant['id']}/menu", headers=restaurant_headers,
                                  json={"name": "Simulation meal", "price": "10.00"})).raise_for_status().json()

        async def move(rider, i):
            headers = {"Authorization": f"Bearer {rider['token']}"}
            while True:
                movement = math.sin(time.monotonic() / 20 + i) * .0002
                response = await client.post(f"/api/riders/{rider['id']}/location", headers=headers,
                                  json={"lat": LAT + (i % 10) * 0.001 + movement, "lng": LNG + (i % 10) * 0.001})
                response.raise_for_status()
                await asyncio.sleep(5)

        movement = [asyncio.create_task(move(r, i)) for i, r in enumerate(actors["riders"])]
        try:
            created = []
            for i, customer in enumerate(actors["customers"]):
                headers = {"Authorization": f"Bearer {customer['token']}", "Idempotency-Key": str(uuid.uuid4())}
                response = await client.post("/api/orders", headers=headers, json={
                    "restaurant_id": restaurant["id"], "items": [{"menu_item_id": item["id"], "quantity": 1}],
                    "delivery_lat": LAT + .01 + (i % 20) * 0.001, "delivery_lng": LNG + .01,
                })
                response.raise_for_status()
                order = response.json()
                raw = json.dumps({"id": f"sim-{uuid.uuid4()}", "type": "payment.succeeded",
                    "data": {"order_id": order["id"], "amount": 10.0}}, separators=(",", ":")).encode()
                timestamp = str(int(time.time()))
                signature = hmac.new(SECRET.encode(), timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
                (await client.post("/api/payments/webhook", content=raw,
                    headers={"X-Signature": f"t={timestamp},v1={signature}", "Content-Type": "application/json"})).raise_for_status()
                (await client.post(f"/api/orders/{order['id']}/status", headers=restaurant_headers,
                    json={"status": "ACCEPTED"})).raise_for_status()
                (await client.post(f"/api/orders/{order['id']}/status", headers=restaurant_headers,
                    json={"status": "READY"})).raise_for_status()
                created.append(order["id"])

            accepted = set()
            delivered = set()
            deadline = time.monotonic() + 120
            rider_headers = [(r, {"Authorization": f"Bearer {r['token']}"}) for r in actors["riders"]]
            async def cycle(rider, headers):
                    response = await client.get(f"/api/riders/{rider['id']}/offers", headers=headers)
                    response.raise_for_status()
                    offers = response.json()["offers"]
                    for offer in offers:
                        response = await client.post(f"/api/riders/{rider['id']}/offers/{offer['offer_id']}/accept", headers=headers)
                        if response.is_success:
                            accepted.add(offer["order_id"])
                        elif response.status_code != 409:
                            response.raise_for_status()
                    route = (await client.get(f"/api/riders/{rider['id']}/route", headers=headers)).raise_for_status().json()["route"]
                    if route:
                        for stop in route["stops"]:
                            response = await client.post(f"/api/orders/{stop['order_id']}/status", headers=headers, json={"status": "PICKED_UP"})
                            response.raise_for_status()
                        for stop in route["stops"]:
                            response = await client.post(f"/api/orders/{stop['order_id']}/status", headers=headers, json={"status": "DELIVERED"})
                            response.raise_for_status()
                            delivered.add(stop["order_id"])
            while len(delivered) < len(created) and time.monotonic() < deadline:
                await asyncio.gather(*(cycle(rider, headers) for rider, headers in rider_headers))
                await asyncio.sleep(1)
            elapsed = round(time.monotonic() - started, 2)
            print(f"created={len(created)} assigned={len(accepted)} delivered={len(delivered)} elapsed_seconds={elapsed}")
            if len(delivered) != len(created):
                raise RuntimeError("Simulator did not deliver all orders before timeout")
        finally:
            for task in movement:
                task.cancel()
            await asyncio.gather(*movement, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(main())
