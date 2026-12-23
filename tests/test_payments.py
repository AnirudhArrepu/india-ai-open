import hashlib
import hmac
import time

import pytest
from fastapi import HTTPException

from tomato_live.core.config import settings
from tomato_live.services.payments import verify_signature


def signed(raw, timestamp):
    digest = hmac.new(settings.payment_webhook_secret.encode(), str(timestamp).encode() + b"." + raw, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def test_signature_uses_raw_body():
    raw = b'{"id":"evt_1"}'
    signature = signed(raw, int(time.time()))
    verify_signature(raw, signature)
    with pytest.raises(HTTPException):
        verify_signature(raw + b" ", signature)


def test_expired_signature_rejected():
    raw = b"{}"
    with pytest.raises(HTTPException):
        verify_signature(raw, signed(raw, int(time.time()) - settings.webhook_tolerance_seconds - 10))
