import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from tomato_live.core.config import settings

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def live():
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(request: Request):
    resources = request.app.state.resources

    async def check_database():
        async with resources.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    try:
        await asyncio.wait_for(asyncio.gather(check_database(), resources.redis.ping()), timeout=settings.dependency_timeout_seconds)
    except Exception:
        return JSONResponse(status_code=503, content={"error": {"code": "not_ready", "message": "Dependency unavailable", "request_id": request.state.request_id}})
    return {"status": "ready"}
