from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
import logging


def install_error_handlers(app: FastAPI):
    def response(request, status, code, message):
        return JSONResponse(status_code=status, content={"error": {"code": code, "message": message, "request_id": getattr(request.state, "request_id", None)}})

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        result = response(request, exc.status_code, "http_error", str(exc.detail))
        result.headers.update(exc.headers or {})
        return result

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        logging.getLogger(__name__).exception("Unhandled request error")
        result = response(request, 500, "internal_error", "Internal server error")
        result.headers["X-Request-ID"] = getattr(request.state, "request_id", "")
        return result

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return response(request, 422, "validation_error", "Invalid request")
