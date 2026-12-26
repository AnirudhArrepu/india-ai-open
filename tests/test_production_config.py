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
