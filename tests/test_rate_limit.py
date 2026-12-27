from uuid import uuid4
import os

import httpx
import pytest

from tomato_live.core.config import settings
from tomato_live.main import app

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="requires Redis")


async def test_rate_limit_is_enforced(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_requests", 2)
    headers = {"Authorization": "Bearer " + str(uuid4())}
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            responses = [await client.get("/api/orders/"+str(uuid4()), headers=headers) for _ in range(3)]
    assert [r.status_code for r in responses] == [401, 401, 429]
    assert responses[-1].headers["retry-after"]
    assert responses[-1].json()["error"]["code"] == "rate_limited"
