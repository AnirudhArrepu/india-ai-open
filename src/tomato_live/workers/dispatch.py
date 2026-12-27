import asyncio
import logging
import socket
from uuid import UUID, uuid4

from sqlalchemy import select

from tomato_live.core.config import settings
from tomato_live.core.resources import Resources
from tomato_live.models.entities import Order, OrderAssignment, RiderOffer
from tomato_live.services.dispatch import offer_order, utcnow
from tomato_live.workers.stream import consume

logger = logging.getLogger(__name__)


async def sweep(resources):
    # Revisit expired offers and orders awaiting a nearby rider.
    async with resources.sessions() as session:
        assigned = select(OrderAssignment.order_id)
        pending = select(RiderOffer.order_id).where(RiderOffer.status == "PENDING", RiderOffer.expires_at > utcnow())
        ids = (await session.scalars(select(Order.id).where(
            Order.status == "READY", Order.id.not_in(assigned), Order.id.not_in(pending)))).all()
    for order_id in ids:
        try:
            await offer_order(resources, order_id)
        except Exception:
            logger.exception("Offer sweep failed order=%s", order_id)


async def run(resources: Resources):
    async def handle(fields):
        if fields["type"] != "order.ready":
            raise ValueError("Unknown dispatch event")
        await offer_order(resources, UUID(fields["order_id"]))

    async def consume_forever():
        while True:
            try:
                await consume(resources.redis, f"{socket.gethostname()}-{uuid4()}", handle)
            except Exception:
                logger.exception("Dispatch consumer disconnected")
                await asyncio.sleep(3)

    async def sweep_forever():
        while True:
            try:
                await sweep(resources)
            except Exception:
                logger.exception("Dispatch sweep failed")
            await asyncio.sleep(5)

    await asyncio.gather(consume_forever(), sweep_forever())


async def main():
    logging.basicConfig(level=settings.log_level.upper())
    resources = Resources(settings)
    try:
        await run(resources)
    finally:
        await resources.close()


if __name__ == "__main__":
    asyncio.run(main())
