import os
import secrets
import time

import jwt
import pytest
from day28_auth import TOOL_ROLES, InvalidToken, allowed, document_roles, issue, verify


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", secrets.token_hex(32))


@pytest.mark.parametrize(
    ("role", "tools"),
    [
        (
            "viewer",
            "describe_dataset read_crm query_gold get_lineage search_documents get_document run_python",
        ),
        (
            "analyst",
            "describe_dataset read_crm read_erp query_gold get_lineage search_documents get_document create_credit_request run_python ask_research_agent",
        ),
        (
            "admin",
            "describe_dataset read_crm read_erp query_gold get_lineage search_documents get_document create_credit_request run_python ask_research_agent",
        ),
        ("research", "describe_dataset search_documents get_document"),
    ],
)
def test_identity_and_entire_matrix(role, tools):
    token = issue("minh", role, 120)
    claims = verify(token)
    assert jwt.get_unverified_header(token)["alg"] == "HS256"
    assert claims["iss"] == "vin-day28" and claims["sub"] == "minh"
    assert claims["exp"] - claims["iat"] == 120 and claims["role"] == role
    assert {tool for tool in TOOL_ROLES if allowed(role, tool)} == set(tools.split())
    assert not allowed(role, "unknown")


@pytest.mark.parametrize(
    "changes",
    [
        {"iss": "other"},
        {"role": "owner"},
        {"role": []},
        {"sub": "   "},
        {"exp": 1},
        {"iat": int(time.time()) + 1800},
        {"iat": {}},
        {"exp": True},
    ],
)
def test_reject_invalid_claims(changes):
    now = int(time.time())
    claims = {
        "iss": "vin-day28",
        "role": "viewer",
        "sub": "user",
        "iat": now,
        "exp": now + 300,
    }
    bad = jwt.encode(claims | changes, os.environ["JWT_SECRET"], algorithm="HS256")
    with pytest.raises(InvalidToken):
        verify(bad)


@pytest.mark.parametrize("key", ["iss", "sub", "role", "iat", "exp"])
def test_reject_missing_claim(key):
    claims = verify(issue("minh", "viewer"))
    del claims[key]
    with pytest.raises(InvalidToken):
        verify(jwt.encode(claims, os.environ["JWT_SECRET"], algorithm="HS256"))


def test_signature_and_algorithm():
    claims = verify(issue("minh", "viewer"))
    for token in (
        "bad",
        jwt.encode(claims, secrets.token_hex(32), algorithm="HS256"),
        jwt.encode(claims, os.environ["JWT_SECRET"], algorithm="HS512"),
        jwt.encode(claims, None, algorithm="none"),
    ):
        with pytest.raises(InvalidToken):
            verify(token)


def test_no_defaults(monkeypatch):
    with pytest.raises(ValueError):
        issue("minh", "unknown")
    with pytest.raises(ValueError):
        issue("minh", "admin", 0)
    assert document_roles("viewer") == ["viewer"]
    assert (
        document_roles("research") == document_roles("analyst") == ["viewer", "analyst"]
    )
    assert document_roles("admin") == ["viewer", "analyst", "admin"]
    assert not allowed("guest", "read_crm")
    monkeypatch.delenv("JWT_SECRET")
    with pytest.raises(RuntimeError):
        issue("minh", "viewer")
