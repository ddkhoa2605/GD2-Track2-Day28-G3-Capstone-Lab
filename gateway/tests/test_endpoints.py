import importlib
import os
import secrets
from pathlib import Path

import httpx
import pytest
from day28_auth import issue

SERVICES = {
    "mcp-data.server": {
        "describe_dataset",
        "read_crm",
        "read_erp",
        "get_lineage",
        "query_gold",
    },
    "mcp-actions.server": {"create_credit_request"},
    "mcp-knowledge.server": {"search_documents", "get_document"},
}
pytestmark = pytest.mark.asyncio


@pytest.fixture(scope="module")
def apps():
    with pytest.MonkeyPatch.context() as env:
        env.syspath_prepend(str(Path(__file__).resolve().parents[1]))
        for key in ("JWT_SECRET", "A2A_TOKEN", "APPROVAL_SECRET"):
            env.setenv(key, secrets.token_hex(32))
        yield {
            name: importlib.import_module(name)
            for name in [*SERVICES, "research-agent.main"]
        }


def client_for(module):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=module.app),
        base_url="http://localhost",
        headers={"Accept": "application/json, text/event-stream"},
    )


async def rpc(client, method, params, role="analyst"):
    response = await client.post(
        "/mcp",
        headers={"Authorization": "Bearer " + issue("tester", role)},
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
    )
    assert response.status_code == 200
    return response.json()["result"]


@pytest.mark.parametrize("name", SERVICES)
async def test_tools_and_denied(apps, name):
    module = apps[name]
    async with module.mcp.session_manager.run(), client_for(module) as client:
        assert (await client.get("/health")).json() == {"status": "ok"}
        assert (await client.post("/mcp")).status_code == 401
        assert (await client.get("/metrics")).status_code == 401
        metrics_key = {"Authorization": "Bearer " + issue("tester", "analyst")}
        assert (await client.get("/metrics", headers=metrics_key)).status_code == 200
        tools = (await rpc(client, "tools/list", {}))["tools"]
        assert {t["name"] for t in tools} == SERVICES[name]
        for tool in tools:
            assert tool["outputSchema"]["type"] == "object"
            assert (
                tool["description"] and "role" not in tool["inputSchema"]["properties"]
            )
        for tool in SERVICES[name] & {"create_credit_request", "read_erp"}:
            denied = await rpc(
                client,
                "tools/call",
                {"name": tool, "arguments": {"role": "admin"}},
                "viewer",
            )
            assert denied["isError"] and "Forbidden" in denied["content"][0]["text"]
        if name == "mcp-data.server":
            result = await rpc(
                client, "tools/call", {"name": "describe_dataset", "arguments": {}}
            )
            assert "crm.accounts" in result["structuredContent"]["datasets"]
        if name == "mcp-actions.server":
            valid = {
                "account_id": "C-10",
                "requested_vnd": 1,
                "reason": "Test",
                "idempotency_key": "12345678",
            }
            for role in ("analyst", "admin"):
                result = await rpc(
                    client,
                    "tools/call",
                    {
                        "name": "create_credit_request",
                        "arguments": valid | {"approved": True},
                    },
                    role,
                )
                assert result["isError"] and "Forbidden" in result["content"][0]["text"]
            counters = (await client.get("/metrics", headers=metrics_key)).text
            assert (
                'outcome="denied",role="analyst",tool="create_credit_request"'
                in counters
            )
            for field, value in [
                ("account_id", "bad"),
                ("requested_vnd", -1),
                ("requested_vnd", 0),
                ("requested_vnd", True),
                ("requested_vnd", 5_000_000_001),
                ("reason", "  "),
                ("idempotency_key", "short"),
                ("idempotency_key", "x" * 81),
            ]:
                result = await rpc(
                    client,
                    "tools/call",
                    {
                        "name": "create_credit_request",
                        "arguments": valid | {field: value},
                    },
                )
                assert result["isError"] and field in result["content"][0]["text"]


@pytest.mark.parametrize("override", [None, "http://custom-pipeline:9000"])
async def test_pipeline_url(apps, monkeypatch, override):
    if override is None:
        monkeypatch.delenv("PIPELINE_URL", raising=False)
    else:
        monkeypatch.setenv("PIPELINE_URL", override)
    monkeypatch.setenv("PIPELINE_TOKEN", "test-only")
    expected = override or "http://pipeline:8000"

    async def send(self, request, **kwargs):
        assert str(request.url) == f"{expected}/lineage/events?limit=3"
        return httpx.Response(200, request=request, json={"gold_version": 12})

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    result = await apps["mcp-data.server"].get_lineage(limit=3)
    assert result["gold_version"] == 12


async def test_a2a_failure_and_card(apps, monkeypatch):
    module = apps["research-agent.main"]

    async def no_documents(question):
        return []

    monkeypatch.setattr(module, "search", no_documents)
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "message/send",
        "params": {
            "message": {
                "role": "user",
                "messageId": "m1",
                "parts": [{"kind": "text", "text": "Điều kiện?"}],
            }
        },
    }
    async with client_for(module) as client:
        assert (await client.get("/.well-known/agent-card.json")).json()["skills"][0][
            "id"
        ] == "policy-research"
        assert (await client.post("/", json=body)).status_code == 401
        headers = {"Authorization": "Bearer " + os.environ["A2A_TOKEN"]}
        response = await client.post("/", json=body, headers=headers)
        assert response.json()["result"]["status"]["state"] == "failed"
        assert (
            'day28_a2a_tasks_total{outcome="failed"}'
            in (await client.get("/metrics", headers=headers)).text
        )
