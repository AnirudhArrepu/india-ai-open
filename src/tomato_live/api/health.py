import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text

from tomato_live.core.config import settings

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def live():
    return {"status": "ok"}


@router.get("/metrics")
async def metrics():
    from tomato_live.core.middleware import COUNTS
    lines = ["# TYPE tomato_http_requests_total counter"]
    for (method, path, status), value in sorted(COUNTS.items()):
        safe_path = path.replace('"', "")
        lines.append(f'tomato_http_requests_total{{method="{method}",path="{safe_path}",status="{status}"}} {value}')
    return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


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
