"""Local JWT adapter implementing the API spec until shared auth is available."""

import os
from secrets import compare_digest
from time import time

import jwt
from fastapi import HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

ISSUER = "vin-day28"
ROLE_PASSWORDS = {"viewer": "VIEWER_PASSWORD", "analyst": "ANALYST_PASSWORD"}
bearer = HTTPBearer(auto_error=False)


def signing_key():
    secret = os.getenv("JWT_SECRET")
    if not secret:
        raise HTTPException(503, "JWT_SECRET chưa cấu hình")
    return secret


def authenticate(username, password):
    variable = ROLE_PASSWORDS.get(username)
    expected = os.getenv(variable) if variable else None
    if not expected or not compare_digest(password.encode(), expected.encode()):
        raise HTTPException(401, "Sai thông tin đăng nhập")
    now = int(time())
    return jwt.encode(
        dict(sub=username, role=username, iss=ISSUER, iat=now, exp=now + 3600),
        signing_key(), algorithm="HS256",
    )


def caller(credentials: HTTPAuthorizationCredentials | None = Security(bearer)):
    if credentials is None:
        raise HTTPException(401, "Thiếu bearer token")
    try:
        claims = jwt.decode(
            credentials.credentials, signing_key(), algorithms=["HS256"],
            issuer=ISSUER, options={"require": ["sub", "role", "iat", "exp"]},
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(401, "Token không hợp lệ") from exc
    if claims["role"] not in ("viewer", "analyst", "admin", "research") or not claims["sub"] or ":" in claims["sub"]:
        raise HTTPException(401, "Danh tính không hợp lệ")
    return claims
