from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from tomato_live.core.config import settings
from tomato_live.models.entities import User

bearer = HTTPBearer(auto_error=False)


def issue_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": str(user.id), "role": user.role, "iss": settings.jwt_issuer,
                       "iat": now, "exp": now + timedelta(seconds=settings.token_ttl_seconds)},
                      settings.jwt_secret, algorithm="HS256")


async def current_user(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> User:
    unauthorized = HTTPException(status_code=401, detail="Invalid or missing token", headers={"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise unauthorized
    try:
        claims = jwt.decode(credentials.credentials, settings.jwt_secret, algorithms=["HS256"],
                            issuer=settings.jwt_issuer, options={"require": ["sub", "exp", "iss", "role"]})
        user_id = UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise unauthorized
    async with request.app.state.resources.sessions() as session:
        user = await session.get(User, user_id)
    if user is None or user.role != claims["role"]:
        raise unauthorized
    return user


def require_role(*roles: str):
    async def authorize(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return user
    return authorize
