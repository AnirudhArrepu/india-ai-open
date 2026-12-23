from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tomato_live.core.config import Settings


class Resources:
    def __init__(self, settings: Settings):
        self.engine = create_async_engine(settings.database_url, pool_pre_ping=True)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.redis = Redis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=settings.dependency_timeout_seconds, socket_timeout=settings.dependency_timeout_seconds)

    async def close(self):
        await self.redis.aclose()
        await self.engine.dispose()
