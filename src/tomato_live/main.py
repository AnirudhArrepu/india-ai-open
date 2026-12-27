"""Application entry point."""

from contextlib import asynccontextmanager
import asyncio
import logging

from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware
from tomato_live.core.body_limit import BodyLimitMiddleware

from tomato_live.api.health import router as health_router
from tomato_live.api.eval import router as eval_router
from tomato_live.api.orders import router as orders_router
from tomato_live.api.payments import router as payments_router
from tomato_live.api.menu import router as menu_router
from tomato_live.api.riders import router as riders_router
from tomato_live.api.tracking import router as tracking_router
from tomato_live.api.support import router as support_router
from tomato_live.api.operations import router as operations_router
from tomato_live.core.config import settings
from tomato_live.core.resources import Resources
from tomato_live.core.middleware import RequestMiddleware
from tomato_live.core.errors import install_error_handlers


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    resources = Resources(settings)
    app.state.resources = resources
    workers = []
    try:
        if settings.inline_workers:
            from tomato_live.workers.dispatch import run as run_dispatch
            from tomato_live.workers.outbox import run as run_outbox

            workers = [
                asyncio.create_task(run_outbox(resources), name="outbox-worker"),
                asyncio.create_task(run_dispatch(resources), name="dispatch-worker"),
            ]
        yield
    finally:
        for worker in workers:
            worker.cancel()
        if workers:
            await asyncio.gather(*workers, return_exceptions=True)
        await resources.close()


app = FastAPI(title="Tomato Live", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts)
app.add_middleware(RequestMiddleware)
app.add_middleware(BodyLimitMiddleware)
install_error_handlers(app)
app.include_router(health_router)
app.include_router(eval_router)
app.include_router(orders_router)
app.include_router(payments_router)
app.include_router(menu_router)
app.include_router(riders_router)
app.include_router(tracking_router)
app.include_router(support_router)
app.include_router(operations_router)
