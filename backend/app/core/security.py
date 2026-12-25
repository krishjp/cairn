from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Union
from jose import JWTError, jwt
from app.core.config import settings


def create_access_token(
    subject: Union[str, Any], expires_delta: timedelta = None, version: int = 0
) -> str:
    """`version` is the user's token_version; raising that retires the token."""
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(
            minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )
    to_encode = {"exp": expire, "sub": str(subject), "ver": version}
    encoded_jwt = jwt.encode(
        to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM
    )
    return encoded_jwt


def create_purpose_token(purpose: str, claims: dict, expires_minutes: int) -> str:
    """
    A signed, short-lived token for one step of a flow. It has no "sub" claim, so it
    can't be used to sign in (see get_current_user).
    """
    expire = datetime.now(timezone.utc) + timedelta(minutes=expires_minutes)
    return jwt.encode(
        {**claims, "purpose": purpose, "exp": expire},
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )


def read_purpose_token(purpose: str, token: str) -> Optional[dict]:
    """The token's claims, or None if it is invalid, expired or for something else."""
    try:
        claims = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        return None
    return claims if claims.get("purpose") == purpose else None
