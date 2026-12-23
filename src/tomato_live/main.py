"""Application entry point."""

from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI

from tomato_live.api.health import router as health_router
from tomato_live.api.eval import router as eval_router
from tomato_live.core.config import settings
from tomato_live.core.resources import Resources
from tomato_live.core.middleware import RequestMiddleware
from tomato_live.core.errors import install_error_handlers


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    resources = Resources(settings)
    app.state.resources = resources
    try:
        yield
    finally:
        await resources.close()


app = FastAPI(title="Tomato Live", lifespan=lifespan)
app.add_middleware(RequestMiddleware)
install_error_handlers(app)
app.include_router(health_router)
app.include_router(eval_router)
