import httpx
import pytest

import tomato_live.main as main_module
from tomato_live.core.config import settings
from tomato_live.main import app


@pytest.mark.asyncio
async def test_liveness_and_request_id():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["X-Request-ID"]


@pytest.mark.asyncio
async def test_inline_workers_start_with_api_and_stop_on_shutdown(monkeypatch):
    started = set()
    stopped = set()

    class FakeResources:
        async def close(self):
            pass

    async def worker(name, resources):
        started.add(name)
        try:
            await asyncio.Event().wait()
        finally:
            stopped.add(name)

    import asyncio
    from tomato_live.workers import dispatch, outbox

    monkeypatch.setattr(settings, "inline_workers", True)
    monkeypatch.setattr(main_module, "Resources", lambda _: FakeResources())
    monkeypatch.setattr(outbox, "run", lambda resources: worker("outbox", resources))
    monkeypatch.setattr(dispatch, "run", lambda resources: worker("dispatch", resources))

    async with main_module.lifespan(app):
        await asyncio.sleep(0)
        assert started == {"outbox", "dispatch"}

    assert stopped == {"outbox", "dispatch"}
