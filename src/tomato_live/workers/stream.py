"""Redis Streams delivery helpers for dispatch consumers."""
import logging
from collections.abc import Awaitable, Callable

from redis.exceptions import ResponseError

from tomato_live.workers.outbox import DISPATCH_STREAM

logger = logging.getLogger(__name__)
GROUP = "dispatch-workers"
DEAD_LETTER = "tomato:dispatch:dead-letter"
ATTEMPTS = "tomato:dispatch:attempts"


async def ensure_group(redis):
    try:
        await redis.xgroup_create(DISPATCH_STREAM, GROUP, id="0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def deliver(redis, message_id, fields, handler: Callable[[dict], Awaitable[None]]):
    """Acknowledge only after successful handling or dead-lettering."""
    try:
        await handler(fields)
    except Exception:
        logger.exception("Dispatch message failed id=%s", message_id)
        attempts = await redis.hincrby(ATTEMPTS, message_id, 1)
        if attempts < 5:
            return
        async with redis.pipeline(transaction=True) as pipe:
            pipe.xadd(DEAD_LETTER, {**fields, "source_id": message_id})
            pipe.xack(DISPATCH_STREAM, GROUP, message_id)
            pipe.hdel(ATTEMPTS, message_id)
            await pipe.execute()
    else:
        async with redis.pipeline(transaction=True) as pipe:
            pipe.xack(DISPATCH_STREAM, GROUP, message_id)
            pipe.hdel(ATTEMPTS, message_id)
            await pipe.execute()


async def consume(redis, consumer: str, handler: Callable[[dict], Awaitable[None]]):
    await ensure_group(redis)
    cursor = "0-0"
    while True:
        # Recover abandoned or failed deliveries after 30 seconds of inactivity.
        claimed = await redis.xautoclaim(DISPATCH_STREAM, GROUP, consumer, 30000, start_id=cursor, count=50)
        cursor = claimed[0]
        for message_id, fields in claimed[1]:
            await deliver(redis, message_id, fields, handler)
        batches = await redis.xreadgroup(GROUP, consumer, {DISPATCH_STREAM: ">"}, count=50, block=1000)
        for _, messages in batches:
            for message_id, fields in messages:
                await deliver(redis, message_id, fields, handler)
