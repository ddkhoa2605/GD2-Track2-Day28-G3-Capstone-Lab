"""Login and request identity shared with the MCP services."""
import os
from secrets import compare_digest
from typing import Annotated

from day28_auth import InvalidToken, issue, verify
from fastapi import HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

ROLE_PASSWORDS = {"viewer": "VIEWER_PASSWORD", "analyst": "ANALYST_PASSWORD"}
bearer = HTTPBearer(auto_error=False)


def authenticate(username, password):
    variable = ROLE_PASSWORDS.get(username)
    expected = os.getenv(variable) if variable else None
    if not expected or not compare_digest(password.encode(), expected.encode()):
        raise HTTPException(401, "Sai thông tin đăng nhập")
    try:
        return issue(username, username)
    except RuntimeError as exc:
        raise HTTPException(503, "JWT_SECRET chưa cấu hình đúng") from exc


def caller(credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer)]):
    if credentials is None:
        raise HTTPException(401, "Thiếu bearer token")
    try:
        claims = verify(credentials.credentials)
    except InvalidToken as exc:
        raise HTTPException(401, "Token không hợp lệ") from exc
    except RuntimeError as exc:
        raise HTTPException(503, "JWT_SECRET chưa cấu hình đúng") from exc
    if ":" in claims["sub"]:
        raise HTTPException(401, "Danh tính không hợp lệ")
    return claims
