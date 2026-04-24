"""
JWT authentication — simplified for personal project.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from pydantic import BaseModel

from app.core.config import settings

bearer_scheme = HTTPBearer(auto_error=False)


class TokenData(BaseModel):
    sub: str
    role: Literal["admin", "viewer"]
    employer_id: int | None = None


def create_access_token(
    subject: str,
    role: Literal["admin", "viewer"] = "admin",
    employer_id: int | None = None,
) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )
    payload = {"sub": subject, "role": role, "exp": expire}
    if employer_id is not None:
        payload["employer_id"] = employer_id
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> TokenData:
    try:
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM]
        )
        return TokenData(
            sub=payload["sub"],
            role=payload.get("role", "admin"),
            employer_id=payload.get("employer_id"),
        )
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        ) from exc


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> TokenData:
    """
    For personal use: if no token provided, default to admin.
    For production: require a valid token.
    """
    if creds is None:
        # Personal project — allow unauthenticated access as admin
        return TokenData(sub="local-admin", role="admin")
    return decode_access_token(creds.credentials)


def require_role(allowed: set[str]):
    async def _check(user: TokenData = Depends(get_current_user)) -> TokenData:
        if user.role not in allowed:
            raise HTTPException(status_code=403, detail="Not permitted")
        return user
    return _check
