"""One short-lived authorization for one human-approved credit request."""

import hashlib
import json
import os
import time

import jwt

from .rbac import PRIVILEGED

HEADER = "x-day28-approval"
ISSUER = "day28-agent-api"
AUDIENCE = "mcp-actions"
ACTION = "create_credit_request"
TTL = 60


class ApprovalConfigurationError(RuntimeError):
    """The agent cannot produce a valid approval with its current configuration."""


def _secret() -> str:
    key = os.getenv("APPROVAL_SECRET", "")
    if len(key.strip()) < 32 or key == os.getenv("JWT_SECRET"):
        raise ApprovalConfigurationError(
            "APPROVAL_SECRET must be separate from JWT_SECRET and at least 32 characters"
        )
    return key


def _digest(
    *, account_id: str, requested_vnd: int, reason: str, idempotency_key: str
) -> str:
    # Same canonical bytes in both processes. The reason never travels in the header.
    values = [ACTION, account_id, requested_vnd, reason, idempotency_key]
    return hashlib.sha256(
        json.dumps(values, separators=(",", ":")).encode()
    ).hexdigest()


def issue_approval(identity: dict, arguments: dict) -> str:
    """Called by Agent API only after the owner approves the pending checkpoint."""
    if identity["role"] not in PRIVILEGED or not identity["sub"]:
        raise ValueError("Invalid approver")
    now = int(time.time())
    return jwt.encode(
        {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": identity["sub"],
            "role": identity["role"],
            "iat": now,
            "exp": now + TTL,
            "digest": _digest(**arguments),
        },
        _secret(),
        algorithm="HS256",
    )


def approved(token: str, identity: dict, arguments: dict) -> bool:
    if not token or identity["role"] not in PRIVILEGED:
        return False
    try:
        claims = jwt.decode(
            token,
            _secret(),
            algorithms=["HS256"],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={
                "require": ["iss", "aud", "sub", "role", "iat", "exp", "digest"],
                "strict_aud": True,
            },
        )
    except (
        jwt.InvalidTokenError,
        ValueError,
        TypeError,
        OverflowError,
        ApprovalConfigurationError,
    ):
        return False
    return (
        claims["sub"] == identity["sub"]
        and claims["role"] == identity["role"]
        and type(claims["iat"]) is int
        and type(claims["exp"]) is int
        and 0 < claims["exp"] - claims["iat"] <= TTL
        and claims["digest"] == _digest(**arguments)
    )
