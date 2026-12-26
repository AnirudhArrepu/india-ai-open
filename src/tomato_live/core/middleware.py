import logging
import time
import uuid
import hashlib
from fastapi.responses import JSONResponse

from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger("tomato_live.requests")
COUNTS = {}


class RequestMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
        start = time.monotonic()
        if request.url.path not in {"/health/live", "/health/ready"}:
            resources = getattr(request.app.state, "resources", None)
            if resources:
                from tomato_live.core.config import settings
                identity = request.headers.get("authorization") or (request.client.host if request.client else "unknown")
                digest = hashlib.sha256(identity.encode()).hexdigest()
                bucket = f"ratelimit:{digest}"
                try:
                    count = await resources.redis.eval(
                        "local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],ARGV[1]) end; return n",
                        1, bucket, settings.rate_limit_window_seconds)
                    if count > settings.rate_limit_requests:
                        return JSONResponse(status_code=429, headers={"X-Request-ID": request_id, "Retry-After": str(settings.rate_limit_window_seconds)},
                            content={"error": {"code": "rate_limited", "message": "Too many requests", "request_id": request_id}})
                except Exception:
                    logger.exception("Rate limiter unavailable, allowing request")
        response = await call_next(request)
        route = getattr(request.scope.get("route"), "path", "unmatched")
        label = (request.method, route, str(response.status_code // 100) + "xx")
        COUNTS[label] = COUNTS.get(label, 0) + 1
        response.headers["X-Request-ID"] = request_id
        logger.info("request id=%s method=%s path=%s status=%s duration_ms=%.1f", request_id, request.method, request.url.path, response.status_code, (time.monotonic() - start) * 1000)
        return response
