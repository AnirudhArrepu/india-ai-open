import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select

from tomato_live.core.config import settings
from tomato_live.core.resources import Resources
from tomato_live.models.entities import OutboxEvent

logger = logging.getLogger(__name__)
DISPATCH_STREAM = "tomato:dispatch"


async def publish_batch(resources: Resources) -> int:
    async with resources.sessions.begin() as session:
        events = (await session.scalars(select(OutboxEvent)
            .where(OutboxEvent.published_at.is_(None))
            .order_by(OutboxEvent.created_at, OutboxEvent.id)
            .limit(100).with_for_update(skip_locked=True))).all()
        for event in events:
            if event.event_type != "order.ready":
                raise ValueError(f"Unknown outbox event type: {event.event_type}")
            await resources.redis.xadd(DISPATCH_STREAM, {
                "event_id": str(event.id), "type": event.event_type,
                "order_id": event.payload["order_id"],
            })
            event.published_at = datetime.now(timezone.utc)
        return len(events)


async def run(resources: Resources):
    delay = 1
    while True:
        try:
            count = await publish_batch(resources)
            delay = 1
            if count < 100:
                await asyncio.sleep(delay)
        except Exception:
            logger.exception("Outbox publication failed")
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)


async def main():
    logging.basicConfig(level=settings.log_level.upper())
    resources = Resources(settings)
    try:
        await run(resources)
    finally:
        await resources.close()


if __name__ == "__main__":
    asyncio.run(main())
