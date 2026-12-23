from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from tomato_live.services.delays import classify_delay
from tomato_live.services.tracking import distance_km


def test_distance():
    assert distance_km(0, 0, 0, 0) == 0
    assert 110 < distance_km(0, 0, 0, 1) < 112


def test_delay_classification():
    order = SimpleNamespace(status="READY", created_at=datetime.now(timezone.utc) - timedelta(minutes=40))
    assert classify_delay(order, False) == "possible_dispatch_delay"
    assert classify_delay(order, True) == "no_delay_evidence"
