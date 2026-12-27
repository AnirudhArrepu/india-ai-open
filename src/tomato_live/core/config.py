from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator, model_validator
from typing import Literal


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["development", "test", "evaluation", "production"] = "development"
    database_url: str = "postgresql+asyncpg://tomato:tomato@localhost:5432/tomato"
    redis_url: str = "redis://localhost:6379/0"
    dependency_timeout_seconds: float = Field(default=3.0, gt=0)
    log_level: str = "INFO"
    jwt_secret: str = "local-development-only-change-me"
    jwt_issuer: str = "tomato-live"
    token_ttl_seconds: int = Field(default=3600, gt=0)
    eval_enabled: bool = False
    inline_workers: bool = False
    payment_webhook_secret: str = "whsec_aiopen_r2_test"
    webhook_tolerance_seconds: int = Field(default=300, gt=0)
    openai_api_key: str = ""
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    support_model: str = "gpt-4o-mini"
    rate_limit_requests: int = Field(default=120, gt=0)
    rate_limit_window_seconds: int = Field(default=60, gt=0)
    dispatch_radius_km: float = Field(default=5, gt=0, le=50)
    surge_enabled: bool = True
    surge_expansion_factor: float = Field(default=2, ge=1, le=5)
    surge_max_radius_km: float = Field(default=15, gt=0, le=100)
    surge_pressure_threshold: float = Field(default=1.5, ge=1)
    batching_enabled: bool = False
    batch_max_detour_km: float = Field(default=2, gt=0)
    batch_max_added_minutes: float = Field(default=5, gt=0)
    route_speed_kmh: float = Field(default=20, gt=0)
    route_service_minutes: float = Field(default=2, ge=0)
    max_request_bytes: int = Field(default=65536, gt=0)
    trusted_hosts: list[str] = ["*"]

    @field_validator("database_url", mode="before")
    @classmethod
    def use_asyncpg_for_render_postgres(cls, value):
        # Render exposes standard PostgreSQL URLs; this service uses asyncpg.
        if isinstance(value, str) and value.startswith("postgres://"):
            return "postgresql+asyncpg://" + value.removeprefix("postgres://")
        if isinstance(value, str) and value.startswith("postgresql://"):
            return "postgresql+asyncpg://" + value.removeprefix("postgresql://")
        return value

    @model_validator(mode="after")
    def production_requirements(self):
        if self.surge_max_radius_km < self.dispatch_radius_km:
            raise ValueError("SURGE_MAX_RADIUS_KM must be at least DISPATCH_RADIUS_KM")
        if self.environment in {"production", "evaluation"}:
            if len(self.jwt_secret) < 32 or self.jwt_secret == "local-development-only-change-me":
                raise ValueError("Production requires a private JWT_SECRET of at least 32 characters")
            if self.environment == "production" and self.payment_webhook_secret == "whsec_aiopen_r2_test":
                raise ValueError("Production requires a private payment webhook secret")
            if self.environment == "production" and self.eval_enabled:
                raise ValueError("Evaluation actors must be disabled in production")
            if "*" in self.trusted_hosts:
                raise ValueError("Production requires explicit TRUSTED_HOSTS")
        return self


settings = Settings()
