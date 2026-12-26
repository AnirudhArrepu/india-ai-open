from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, model_validator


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
    dispatch_radius_km: float = Field(default=5, gt=0, le=50)
    batching_enabled: bool = False
    batch_max_detour_km: float = Field(default=2, gt=0)
    max_request_bytes: int = Field(default=65536, gt=0)
    trusted_hosts: list[str] = ["*"]

    @model_validator(mode="after")
    def production_requirements(self):
        if self.environment == "production":
            if len(self.jwt_secret) < 32 or self.jwt_secret == "local-development-only-change-me":
                raise ValueError("Production requires a private JWT_SECRET of at least 32 characters")
            if self.payment_webhook_secret == "whsec_aiopen_r2_test":
                raise ValueError("Production requires a private payment webhook secret")
            if self.eval_enabled:
                raise ValueError("Evaluation actors must be disabled in production")
            if "*" in self.trusted_hosts:
                raise ValueError("Production requires explicit TRUSTED_HOSTS")
        return self


settings = Settings()
