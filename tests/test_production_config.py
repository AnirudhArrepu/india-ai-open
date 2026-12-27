import pytest
from pydantic import ValidationError

from tomato_live.core.config import Settings


def test_production_rejects_development_credentials():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, environment="production")


def test_production_requires_disabled_eval():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, environment="production", jwt_secret="a" * 40,
                 payment_webhook_secret="private-secret", trusted_hosts=["example.com"], eval_enabled=True)


def test_evaluation_accepts_required_test_hooks_with_strong_auth():
    settings = Settings(_env_file=None, environment="evaluation", jwt_secret="a" * 40,
                        trusted_hosts=["evaluation.example.com"], eval_enabled=True,
                        payment_webhook_secret="whsec_aiopen_r2_test")
    assert settings.eval_enabled


def test_evaluation_still_rejects_default_jwt_secret():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, environment="evaluation", trusted_hosts=["evaluation.example.com"])


@pytest.mark.parametrize("url", [
    "postgres://user:pass@host:5432/db",
    "postgresql://user:pass@host:5432/db",
])
def test_standard_managed_postgres_url_uses_asyncpg(url):
    settings = Settings(_env_file=None, database_url=url)
    assert settings.database_url == "postgresql+asyncpg://user:pass@host:5432/db"
