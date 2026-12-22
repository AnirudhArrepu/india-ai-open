from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"
    database_url: str = "postgresql+asyncpg://tomato:tomato@localhost:5432/tomato"
    redis_url: str = "redis://localhost:6379/0"
    dependency_timeout_seconds: float = Field(default=3.0, gt=0)
    log_level: str = "INFO"


settings = Settings()
