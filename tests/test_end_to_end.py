import asyncio
import hashlib
import hmac
import json
import os
import time

import httpx
import pytest
from sqlalchemy import select, func

from tomato_live.core.config import settings
from tomato_live.main import app
from tomato_live.models.entities import OrderAssignment
from tomato_live.services.dispatch import offer_order

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="requires PostgreSQL and Redis")


@pytest.mark.asyncio
async def test_paid_order_batch_route_and_delivery(monkeypatch):
    monkeypatch.setattr(settings, "database_url", os.environ["TEST_DATABASE_URL"])
    monkeypatch.setattr(settings, "eval_enabled", True)
    monkeypatch.setattr(settings, "batching_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_requests", 10000)
    from uuid import uuid4
    base_lat = -50 + (uuid4().int % 1000000) / 10000
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.post("/api/eval/actors", json={
                "riders": 1, "restaurants": 1, "customers": 2, "rider_capacity": 2,
                "near": {"lat": base_lat, "lng": 77.59}})
            assert response.status_code == 200, response.text
            actors = response.json()
            rider, restaurant = actors["riders"][0], actors["restaurants"][0]
            def auth(actor):
                return {"Authorization": "Bearer " + actor["token"]}
            rh = auth(rider)
            menu = await client.post(f"/api/restaurants/{restaurant['id']}/menu",
                headers=auth(restaurant), json={"name": "Meal", "price": "25.00"})
            assert menu.status_code == 201, menu.text
            item = menu.json()
            ping = await client.post(f"/api/riders/{rider['id']}/location", headers=rh,
                                    json={"lat": base_lat, "lng": 77.59})
            assert ping.status_code == 200
            orders = []
            for i, customer in enumerate(actors["customers"]):
                payload = {"restaurant_id": restaurant["id"],
                    "items": [{"menu_item_id": item["id"], "quantity": 1}],
                    "delivery_lat": base_lat + .01 + i * .001, "delivery_lng": 77.59}
                headers = {**auth(customer), "Idempotency-Key": "same-key"}
                results = await asyncio.gather(*(client.post("/api/orders", headers=headers, json=payload) for _ in range(2)))
                assert all(r.status_code == 201 for r in results), [r.text for r in results]
                assert results[0].json()["id"] == results[1].json()["id"]
                order_id = results[0].json()["id"]
                orders.append(order_id)
                unpaid = await client.post(f"/api/orders/{order_id}/status", headers=auth(restaurant),
                                           json={"status": "ACCEPTED"})
                assert unpaid.status_code == 409
                raw = json.dumps({"id": order_id, "type": "payment.succeeded",
                                  "data": {"order_id": order_id, "amount": 25}}).encode()
                timestamp = str(int(time.time()))
                signature = hmac.new(settings.payment_webhook_secret.encode(), timestamp.encode()+b"."+raw, hashlib.sha256).hexdigest()
                webhook_headers = {"X-Signature": f"t={timestamp},v1={signature}"}
                forged = await client.post("/api/payments/webhook", content=raw+b" ", headers=webhook_headers)
                assert forged.status_code == 401
                for duplicate in (False, True):
                    paid = await client.post("/api/payments/webhook", content=raw, headers=webhook_headers)
                    assert paid.status_code == (409 if duplicate else 200)
                    if not duplicate:
                        assert paid.json()["duplicate"] is False
                for status in ("ACCEPTED", "READY"):
                    response = await client.post(f"/api/orders/{order_id}/status", headers=auth(restaurant), json={"status": status})
                    assert response.status_code == 200, response.text
                from uuid import UUID
                await offer_order(app.state.resources, UUID(order_id))
                offers = (await client.get(f"/api/riders/{rider['id']}/offers", headers=rh)).json()["offers"]
                offer = next(o for o in offers if o["order_id"] == order_id)
                accepted = await client.post(f"/api/riders/{rider['id']}/offers/{offer['offer_id']}/accept", headers=rh)
                assert accepted.status_code == 200, accepted.text
            route = (await client.get(f"/api/riders/{rider['id']}/route", headers=rh)).json()["route"]
            assert len(route["stops"]) == 2
            assert all(s["added_minutes"] <= settings.batch_max_added_minutes for s in route["stops"])
            assert route["saved_km"] > 0
            forbidden = await client.get(f"/api/ops/restaurants/{restaurant['id']}/pressure", headers=auth(restaurant))
            assert forbidden.status_code == 403
            from tomato_live.models.entities import User
            from tomato_live.core.auth import issue_token
            async with app.state.resources.sessions.begin() as session:
                admin = User(role="admin")
                session.add(admin)
                await session.flush()
                admin_headers = {"Authorization": "Bearer " + issue_token(admin)}
            pressure = await client.get(f"/api/ops/restaurants/{restaurant['id']}/pressure", headers=admin_headers)
            assert pressure.status_code == 200, pressure.text
            history = await client.get(f"/api/ops/orders/{orders[0]}/dispatch", headers=admin_headers)
            assert history.status_code == 200
            assert history.json()["offers"][0]["pressure"]["base_radius_km"] == settings.dispatch_radius_km
            viewer = await client.get("/api/riders/route-viewer")
            assert viewer.status_code == 200
            assert "Delivery waypoint diagram" in viewer.text
            from tomato_live.models.entities import Order
            from tomato_live.services.tracking import snapshot
            snapshots = []
            for stop in route["stops"]:
                async with app.state.resources.sessions() as session:
                    record = await session.get(Order, UUID(stop["order_id"]))
                snapshots.append(await snapshot(app.state.resources, record))
            assert snapshots[0]["eta_minutes"] <= snapshots[1]["eta_minutes"]
            outsider = await client.get(f"/api/orders/{orders[0]}", headers=auth(actors["customers"][1]))
            assert outsider.status_code == 404
            for order_id in orders:
                response = await client.post(f"/api/orders/{order_id}/status", headers=rh, json={"status": "PICKED_UP"})
                assert response.status_code == 200, response.text
            reversed_delivery = await client.post(f"/api/orders/{route['stops'][1]['order_id']}/status", headers=rh, json={"status": "DELIVERED"})
            assert reversed_delivery.status_code == 409
            for stop in route["stops"]:
                response = await client.post(f"/api/orders/{stop['order_id']}/status", headers=rh, json={"status": "DELIVERED"})
                assert response.status_code == 200, response.text
            assert (await client.get(f"/api/riders/{rider['id']}/route", headers=rh)).json()["route"] is None
            terminal_stream = await client.get(f"/api/orders/{orders[0]}/track", headers=auth(actors["customers"][0]))
            assert terminal_stream.status_code == 200
            assert "event: tracking" in terminal_stream.text
            assert '"status":"DELIVERED"' in terminal_stream.text
            from types import SimpleNamespace
            from tomato_live.api import support
            calls = []
            class ModelMessage:
                content = "Your order was CANCELLED."
                tool_calls = [SimpleNamespace(id="lookup1", function=SimpleNamespace(name="get_order_state"))]
                def model_dump(self, **kwargs):
                    return {"role": "assistant", "content": None, "tool_calls": [
                        {"id": "lookup1", "type": "function", "function": {"name": "get_order_state", "arguments": "{}"}}]}
            class FakeAI:
                def __init__(self, **kwargs):
                    self.chat = SimpleNamespace(completions=self)
                async def __aenter__(self):
                    return self
                async def __aexit__(self, *args):
                    pass
                async def create(self, **kwargs):
                    calls.append(kwargs)
                    message = ModelMessage() if len(calls) == 1 else SimpleNamespace(content="Your order has been delivered.")
                    return SimpleNamespace(choices=[SimpleNamespace(message=message)])
            monkeypatch.setattr(support, "AsyncOpenAI", FakeAI)
            monkeypatch.setattr(settings, "openai_api_key", "test-provider-key")
            answer = await client.post("/api/support/ask", headers=auth(actors["customers"][0]),
                                      json={"order_id": orders[0], "question": "Where is my order?"})
            assert answer.status_code == 200, answer.text
            assert answer.json()["order"]["status"] == "DELIVERED"
            assert len(calls) == 1
            assert calls[0]["tool_choice"]["function"]["name"] == "get_order_state"
            assert "DELIVERED" in answer.json()["answer"]
            assert "CANCELLED" not in answer.json()["answer"]
            async with app.state.resources.sessions() as session:
                count = await session.scalar(select(func.count()).select_from(OrderAssignment).where(OrderAssignment.active.is_(True), OrderAssignment.rider_id == UUID(rider["id"])))
                assert count == 0
