from types import SimpleNamespace

from tomato_live.core.config import settings
from tomato_live.services.routing import plan


def order(id, lat, lng):
    return SimpleNamespace(id=id, delivery_lat=lat, delivery_lng=lng)


def test_nearest_dropoff_first():
    route = plan([order("far", 0, .02), order("near", 0, .01)], SimpleNamespace(lat=0, lng=0))
    assert [s["order_id"] for s in route["stops"]] == ["near", "far"]
    assert route["saved_km"] > 0


def test_opposite_directions_rejected(monkeypatch):
    monkeypatch.setattr(settings, "batch_max_added_minutes", 1)
    assert plan([order("east", 0, .02), order("west", 0, -.02)], SimpleNamespace(lat=0, lng=0)) is None


def test_persisted_order_is_preserved():
    route = plan([order("far", 0, .02), order("near", 0, .01)], SimpleNamespace(lat=0, lng=0), preserve_order=True)
    assert [s["order_id"] for s in route["stops"]] == ["far", "near"]
