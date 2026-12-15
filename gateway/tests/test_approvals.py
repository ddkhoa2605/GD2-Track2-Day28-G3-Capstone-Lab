import os
import secrets
import time

import jwt
import pytest
from day28_auth import issue, verify
from day28_auth.approvals import TTL, approved, issue_approval

ARGS = {
    "account_id": "C-100",
    "requested_vnd": 2_000_000,
    "reason": "Thử nghiệm",
    "idempotency_key": "test-key-123",
}
USER = {"sub": "tester", "role": "analyst"}


@pytest.fixture(autouse=True)
def configure(monkeypatch):
    for name in ("APPROVAL_SECRET", "JWT_SECRET"):
        monkeypatch.setenv(name, secrets.token_hex(32))


@pytest.mark.parametrize("role", ["analyst", "admin"])
def test_proof_is_bound_to_caller_and_request(role):
    identity = verify(issue("tester", role))
    proof = issue_approval(identity, ARGS)
    assert approved(proof, identity, ARGS)
    assert not approved(proof, identity | {"sub": "other"}, ARGS)
    assert not approved(
        proof, identity | {"role": "admin" if role == "analyst" else "analyst"}, ARGS
    )
    assert not approved(issue("tester", role), identity, ARGS)
    assert not approved("", identity, ARGS)
    for change in (
        {"account_id": "C-101"},
        {"requested_vnd": 1},
        {"reason": "changed"},
        {"idempotency_key": "test-key-456"},
    ):
        assert not approved(proof, identity, ARGS | change)


@pytest.mark.parametrize("role", ["viewer", "research"])
def test_no_unprivileged_approval(role):
    with pytest.raises(ValueError):
        issue_approval(USER | {"role": role}, ARGS)


@pytest.mark.parametrize(
    "change",
    [
        {"iss": "elsewhere"},
        {"aud": "other"},
        {"exp": 0},
        {"exp": int(time.time()) + TTL * 3},
        {"iat": int(time.time()) + TTL},
    ],
)
def test_wrong_scope_or_time(change):
    key = os.environ["APPROVAL_SECRET"]
    token = issue_approval(USER, ARGS)
    claims = jwt.decode(token, key, algorithms=["HS256"], audience="mcp-actions")
    assert claims["exp"] - claims["iat"] == TTL
    assert "reason" not in claims
    assert not approved(jwt.encode(claims | change, key, algorithm="HS256"), USER, ARGS)


def test_separate_secret_and_fail_closed(monkeypatch):
    token = issue_approval(USER, ARGS)
    for key in ("", "weak", os.environ["JWT_SECRET"], secrets.token_hex(32)):
        monkeypatch.setenv("APPROVAL_SECRET", key)
        assert not approved(token, USER, ARGS)
    monkeypatch.delenv("APPROVAL_SECRET")
    with pytest.raises(RuntimeError):
        issue_approval(USER, ARGS)
