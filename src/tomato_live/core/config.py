from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"
    database_url: str = "postgresql+asyncpg://tomato:tomato@localhost:5432/tomato"
    redis_url: str = "redis://localhost:6379/0"
    dependency_timeout_seconds: float = Field(default=3.0, gt=0)
    log_level: str = "INFO"
    jwt_secret: str = "local-development-only-change-me"
    jwt_issuer: str = "tomato-live"
    token_ttl_seconds: int = Field(default=3600, gt=0)
    eval_enabled: bool = False
    payment_webhook_secret: str = "whsec_aiopen_r2_test"
    webhook_tolerance_seconds: int = Field(default=300, gt=0)
    openai_api_key: str = ""
    support_model: str = "gpt-4o-mini"
    rate_limit_requests: int = Field(default=120, gt=0)
    rate_limit_window_seconds: int = Field(default=60, gt=0)


settings = Settings()
