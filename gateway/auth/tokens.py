import os
import time

import jwt

from .rbac import ROLES

ISSUER = "vin-day28"


class InvalidToken(ValueError):
    """Translate to HTTP 401 without echoing the token."""


def _secret() -> str:
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret.strip()) < 24:
        raise RuntimeError("JWT_SECRET must contain at least 24 characters")
    return secret


def _valid_identity(sub, role) -> bool:
    return (
        isinstance(sub, str)
        and bool(sub.strip())
        and isinstance(role, str)
        and role in ROLES
    )


def issue(sub: str, role: str, ttl: int = 3600) -> str:
    if not _valid_identity(sub, role) or type(ttl) is not int or ttl <= 0:
        raise ValueError("Invalid subject, role or lifetime")
    now = int(time.time())
    return jwt.encode(
        {"iss": ISSUER, "sub": sub, "role": role, "iat": now, "exp": now + ttl},
        _secret(),
        algorithm="HS256",
    )


def verify(token: str) -> dict:
    try:
        claims = jwt.decode(
            token,
            _secret(),
            algorithms=["HS256"],
            issuer=ISSUER,
            options={"require": ["iss", "sub", "role", "iat", "exp"]},
        )
    except (jwt.InvalidTokenError, TypeError, ValueError, OverflowError) as exc:
        raise InvalidToken("Invalid or expired token") from exc
    if (
        not _valid_identity(claims["sub"], claims["role"])
        or type(claims["iat"]) is not int
        or type(claims["exp"]) is not int
        or claims["exp"] <= claims["iat"]
    ):
        raise InvalidToken("Invalid token claims")
    return claims
