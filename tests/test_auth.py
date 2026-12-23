from uuid import uuid4

import jwt

from tomato_live.core.auth import issue_token
from tomato_live.core.config import settings
from tomato_live.models.entities import User


def test_token_claims():
    user = User(id=uuid4(), role="rider")
    claims = jwt.decode(issue_token(user), settings.jwt_secret, algorithms=["HS256"], issuer=settings.jwt_issuer)
    assert claims["sub"] == str(user.id)
    assert claims["role"] == "rider"
