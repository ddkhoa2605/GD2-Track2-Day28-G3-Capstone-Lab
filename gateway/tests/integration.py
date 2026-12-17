"""Docker-only smoke test. Real PostgreSQL + Qdrant, fake pipeline, embeddings and chat."""

import asyncio
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from uuid import uuid4

import httpx
import psycopg
from day28_auth import issue
from day28_auth.approvals import HEADER, issue_approval
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from psycopg import sql

DATA = "http://mcp-data:28112"
ACTIONS = "http://mcp-actions:28114"
KNOWLEDGE = "http://mcp-knowledge:28113"
RESEARCH = "http://research-agent:28111"
AGENT = "http://agent-api:8000"
VECTOR = [1.0] + [0.0] * 383


def bearer(name):
    return "Bearer " + os.environ[name]


class Fixtures(BaseHTTPRequestHandler):
    """Minimal upstream responses. Fail if a service uses another service's key."""

    def reply(self, key, data):
        if self.headers.get("Authorization") != bearer(key):
            self.send_error(401)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        data = {
            "/facts/C-17": {"gold_version": 12, "confirmed_total_vnd": 125},
            "/facts/C-18": {"confirmed_total_vnd": 10},
            "/gold/region_summary": {"gold_version": 12, "regions": []},
            "/lineage/events?limit=3": [{"eventType": "COMPLETE"}],
            "/publication": {"gold_version": 12},
        }
        self.reply("PIPELINE_TOKEN", data[self.path])

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/v1/embeddings" and body["model"] == "embed":
            vec = VECTOR if body["input"] != ["bad-dimension"] else [1.0]
            self.reply("LITELLM_KEY_KNOWLEDGE", {"data": [{"embedding": vec}]})
        elif self.path == "/v1/chat/completions" and body["model"] == "llm":
            prompt = json.loads(body["messages"][1]["content"])
            ids = {hit["doc_id"] for hit in prompt["documents"]}
            assert ids == {"DOC-CREDIT-01", "DOC-CREDIT-02"}
            reference = (
                "DOC-CREDIT-99"
                if prompt["question"] == "bad-source"
                else "DOC-CREDIT-02"
            )
            self.reply(
                "LITELLM_KEY_RESEARCH",
                {
                    "choices": [
                        {"message": {"content": f"Trần thử nghiệm [{reference}]."}}
                    ]
                },
            )
        else:
            self.send_error(400)


def seed_database(db):
    db.execute(
        sql.SQL("CREATE ROLE agent_app LOGIN PASSWORD {}").format(
            sql.Literal(os.environ["APP_DB_PASSWORD"])
        )
    )
    db.execute("""
        CREATE SCHEMA crm;
        CREATE SCHEMA erp;
        CREATE TABLE crm.accounts (
           id text PRIMARY KEY, display_name text, region text, segment text,
           status text, credit_vnd bigint, updated_at timestamptz);
        CREATE TABLE erp.orders (
           id text PRIMARY KEY, account_id text REFERENCES crm.accounts,
           amount_vnd bigint, status text, updated_at timestamptz);
        CREATE TABLE erp.credit_requests (
           id text PRIMARY KEY, account_id text REFERENCES crm.accounts, requested_vnd bigint,
           reason text, status text, idempotency_key text UNIQUE, updated_at timestamptz);
        GRANT USAGE ON SCHEMA crm,erp TO agent_app;
        GRANT SELECT ON ALL TABLES IN SCHEMA crm,erp TO agent_app;
        GRANT INSERT ON erp.credit_requests TO agent_app;
        INSERT INTO crm.accounts VALUES ('C-17','Công ty thử','Bắc','sme','active',100,now());
        INSERT INTO erp.orders VALUES ('O-91','C-17',125,'confirmed',now());
    """)


async def seed_documents(client):
    url = "http://qdrant:6333/collections/docs"
    headers = {"api-key": os.environ["QDRANT_API_KEY"]}
    result = await client.put(
        url, headers=headers, json={"vectors": {"size": 384, "distance": "Cosine"}}
    )
    result.raise_for_status()
    points = [
        {
            "id": i,
            "vector": VECTOR,
            "payload": {
                "doc_id": f"DOC-CREDIT-0{i}",
                "category": "credit",
                "min_role": role,
                "title": "Chính sách",
                "content": f"Phạm vi {role}",
            },
        }
        for i, role in enumerate(["viewer", "analyst", "admin"], 1)
    ]
    result = await client.put(
        url + "/points?wait=true", headers=headers, json={"points": points}
    )
    result.raise_for_status()


async def rpc(client, url, role, method, proof=None, **params):
    response = await client.post(
        url + "/mcp",
        headers={
            "Authorization": "Bearer " + issue("test", role),
            "Accept": "application/json, text/event-stream",
            **({HEADER: proof} if proof else {}),
        },
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
    )
    response.raise_for_status()
    return response.json()["result"]


async def call(client, url, tool, role="analyst", error=None, proof=None, **args):
    result = await rpc(
        client, url, role, "tools/call", proof=proof, name=tool, arguments=args
    )
    if error:
        assert result["isError"] and error in result["content"][0]["text"], result
        return None
    assert not result.get("isError"), result
    return result["structuredContent"]


async def check_data(client):
    tools = set()
    for url in (DATA, KNOWLEDGE, ACTIONS):
        listing = await rpc(client, url, "admin", "tools/list")
        tools.update(t["name"] for t in listing["tools"])
    assert len(tools) == 8
    assert (
        "crm.accounts"
        in (await call(client, DATA, "describe_dataset", "research"))["datasets"]
    )
    crm = await call(
        client,
        DATA,
        "read_crm",
        "viewer",
        region="Bắc",
        segment="sme",
        account_id="C-17",
    )
    assert crm["accounts"][0]["credit_vnd"] == 100
    await call(client, DATA, "read_erp", "viewer", error="Forbidden")
    await call(client, DATA, "read_crm", "research", error="Forbidden")
    erp = await call(client, DATA, "read_erp", account_id="C-17", status="confirmed")
    assert erp["orders"][0]["id"] == "O-91"
    assert (await call(client, DATA, "query_gold", account_id="C-17"))[
        "confirmed_total_vnd"
    ] == 125
    assert (await call(client, DATA, "query_gold", view="region_summary"))[
        "gold_version"
    ] == 12
    await call(client, DATA, "query_gold", account_id="C-18", error="gold_version")
    assert (await call(client, DATA, "get_lineage", limit=3))["gold_version"] == 12
    print("Direct MCP: 8 tools, CRM/ERP + RBAC OK, fixture Gold and lineage OK")


async def check_actions(client, db):
    args = {
        "account_id": "C-17",
        "requested_vnd": 5_000_000_000,
        "reason": "Kiểm thử",
        "idempotency_key": uuid4().hex,
    }
    await call(
        client, ACTIONS, "create_credit_request", "viewer", error="Forbidden", **args
    )
    identity = {"sub": "test", "role": "analyst"}
    proof = issue_approval(identity, args)
    for invalid in (
        None,
        issue_approval(identity | {"sub": "other"}, args),
        issue("test", "analyst"),
    ):
        await call(
            client,
            ACTIONS,
            "create_credit_request",
            error="Forbidden",
            proof=invalid,
            **args,
        )
    await call(
        client,
        ACTIONS,
        "create_credit_request",
        error="Forbidden",
        proof=proof,
        **(args | {"requested_vnd": 1}),
    )
    missing = args | {"account_id": "C-18"}
    await call(
        client,
        ACTIONS,
        "create_credit_request",
        error="không tồn tại",
        proof=issue_approval(identity, missing),
        **missing,
    )
    assert db.execute("SELECT count(*) FROM erp.credit_requests").fetchone() == (0,)
    results = await asyncio.gather(
        *(
            call(client, ACTIONS, "create_credit_request", proof=proof, **args)
            for _ in range(8)
        )
    )
    assert len({r["request_id"] for r in results}) == 1
    assert sum(r["created"] for r in results) == 1
    assert sum(r["idempotent_replay"] for r in results) == 7
    rid = results[0]["request_id"]
    assert re.fullmatch("R-[0-9]+", rid)
    await call(
        client,
        ACTIONS,
        "create_credit_request",
        error="yêu cầu khác",
        proof=issue_approval(identity, args | {"requested_vnd": 1}),
        **(args | {"requested_vnd": 1}),
    )
    rows = db.execute("SELECT id,status FROM erp.credit_requests").fetchall()
    assert rows == [(rid, "submitted")]
    erp = await call(client, DATA, "read_erp", kind="credit_requests")
    assert erp["credit_requests"][0]["id"] == rid
    print(
        "PostgreSQL: invalid, missing, mismatched or altered approval -> 0 rows. 8 approved concurrent calls -> 1 created, 7 replayed, 1 submitted row, conflict rejected"
    )


async def check_documents(client):
    for role, count in (("viewer", 1), ("analyst", 2), ("research", 2), ("admin", 3)):
        docs = await call(
            client, KNOWLEDGE, "search_documents", role, query="trần", category="credit"
        )
        assert {d["doc_id"] for d in docs["documents"]} == {
            f"DOC-CREDIT-0{i}" for i in range(1, count + 1)
        }
    await call(
        client,
        KNOWLEDGE,
        "get_document",
        "viewer",
        doc_id="DOC-CREDIT-02",
        error="Không tìm thấy",
    )
    doc = await call(
        client, KNOWLEDGE, "get_document", "analyst", doc_id="DOC-CREDIT-02"
    )
    assert doc["content"] == "Phạm vi analyst"
    await call(
        client, KNOWLEDGE, "search_documents", query="bad-dimension", error="384"
    )
    print(
        "Qdrant: role-filtered search and exact lookup OK, rejected invalid embedding"
    )


async def check_research(client):
    assert (
        await client.get(RESEARCH + "/.well-known/agent-card.json")
    ).status_code == 200
    assert (await client.post(RESEARCH + "/", json={})).status_code == 401
    for question, state in (("trần", "completed"), ("bad-source", "failed")):
        body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "message/send",
            "params": {
                "message": {
                    "messageId": uuid4().hex,
                    "role": "user",
                    "parts": [{"kind": "text", "text": question}],
                }
            },
        }
        res = await client.post(
            RESEARCH + "/", json=body, headers={"Authorization": bearer("A2A_TOKEN")}
        )
        task = res.json()["result"]
        assert task["status"]["state"] == state, task
        if state == "completed":
            artifacts = {a["name"]: a["parts"][0] for a in task["artifacts"]}
            assert "[DOC-CREDIT-02]" in artifacts["answer"]["text"]
            assert artifacts["sources"]["data"]["doc_ids"] == ["DOC-CREDIT-02"]
    metrics = await client.get(
        RESEARCH + "/metrics", headers={"Authorization": bearer("A2A_TOKEN")}
    )
    for outcome in ("completed", "failed"):
        assert f'day28_a2a_tasks_total{{outcome="{outcome}"}} 1.0' in metrics.text
    print(
        "A2A: public card 200, missing token 401, valid citation completed, unknown citation failed, metrics OK"
    )


async def check_proxy():
    for role in ("analyst", "viewer"):
        jwt = issue("test", role)
        headers = {"x-litellm-api-key": bearer("LITELLM_KEY_AGENT")}
        for alias in ("mcp_data", "mcp_knowledge", "mcp_actions"):
            headers[f"x-mcp-{alias}-authorization"] = f"Bearer {jwt}"
        async with (
            httpx.AsyncClient(headers=headers, timeout=25) as http,
            streamable_http_client("http://proxy:4000/mcp", http_client=http) as (
                receive,
                send,
                _,
            ),
            ClientSession(receive, send) as session,
        ):
            await session.initialize()
            tools = {
                t.name.rsplit("-", 1)[-1]: t.name
                for t in (await session.list_tools()).tools
            }
            assert set(tools) == {
                "describe_dataset",
                "read_crm",
                "read_erp",
                "query_gold",
                "get_lineage",
                "search_documents",
                "get_document",
                "create_credit_request",
            }, tools
            crm = await session.call_tool(tools["read_crm"], {"account_id": "C-17"})
            assert not crm.isError and "C-17" in crm.content[0].text
            erp = await session.call_tool(tools["read_erp"], {"account_id": "C-17"})
            if role == "viewer":
                assert (
                    "Forbidden" in erp.content[0].text
                    and "O-91" not in erp.content[0].text
                )
            else:
                assert not erp.isError and "O-91" in erp.content[0].text
    print(
        "LiteLLM /mcp: 8 tools, JWT forwarding OK, viewer CRM allowed / ERP denied, analyst ERP allowed"
    )


async def check_approval_flow(client, db):
    async def login(role):
        response = await client.post(
            AGENT + "/auth/login",
            json={"username": role, "password": os.environ[role.upper() + "_PASSWORD"]},
        )
        response.raise_for_status()
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    viewer = await login("viewer")
    analyst = await login("analyst")

    async def document(who, doc_id):
        return await client.post(
            AGENT + "/tools/call",
            headers=who,
            json={"tool": "get_document", "args": {"doc_id": doc_id}},
        )

    allowed = await document(analyst, "DOC-CREDIT-02")
    assert allowed.status_code == 200
    assert allowed.json()["result"]["doc_id"] == "DOC-CREDIT-02"
    hidden = await document(viewer, "DOC-CREDIT-02")
    missing = await document(viewer, "DOC-CREDIT-99")
    assert hidden.status_code == missing.status_code == 403, hidden.status_code
    assert (
        hidden.json()
        == missing.json()
        == {"detail": "Không thể truy cập tài liệu này."}
    )
    print(
        "Agent + LiteLLM + Knowledge: analyst 200, restricted and missing IDs both 403"
    )

    def rows():
        return db.execute(
            "SELECT id,status FROM erp.credit_requests WHERE requested_vnd=2000000"
        ).fetchall()

    for who, tool in ((analyst, "create_credit_request"), (viewer, "read_erp")):
        blocked = await client.post(
            AGENT + "/tools/call", headers=who, json={"tool": tool}
        )
        assert blocked.status_code == 403
    chat = {
        "message": "Tạo yêu cầu nâng hạn mức 2000000 VND cho C-17, lý do kiểm tra duyệt"
    }

    async def ask():
        response = await client.post(AGENT + "/chat", headers=analyst, json=chat)
        response.raise_for_status()
        assert response.json()["status"] == "approval_required"
        chat["thread_id"] = response.json()["thread_id"]

    async def resume(who, decision):
        return await client.post(
            AGENT + "/chat/resume",
            headers=who,
            json={"thread_id": chat["thread_id"], "approve": decision},
            timeout=45,
        )

    await ask()
    assert not rows()
    assert (await resume(viewer, True)).status_code == 403
    assert not rows()
    rejected = await resume(analyst, False)
    assert rejected.status_code == 200 and "từ chối" in rejected.json()["answer"]
    assert not rows()
    for _ in range(2):
        await ask()
        result = await resume(analyst, True)
        result.raise_for_status()
        answer = result.json()["answer"]
        assert len(rows()) == 1 and rows()[0][0] in answer, answer
        assert rows()[0][1] == "submitted"
        assert (await resume(analyst, True)).status_code == 409
    print(
        "Agent + LiteLLM + MCP + PostgreSQL: pending=0, viewer=403, rejection=0, approved=1, re-approved=1 same ID, duplicate resume=409"
    )


async def check_scrapes(client):
    jobs = {"mcp-data", "mcp-knowledge", "mcp-actions", "research-agent"}
    for _ in range(30):
        response = await client.get(
            "http://prometheus:9090/api/v1/targets?state=active"
        )
        response.raise_for_status()
        targets = {
            t["labels"]["job"]: t["health"]
            for t in response.json()["data"]["activeTargets"]
            if t["labels"]["job"] in jobs
        }
        if targets == dict.fromkeys(jobs, "up"):
            print("Prometheus 4/4 UP", targets)
            return
        await asyncio.sleep(1)
    raise AssertionError(targets)


async def main():
    with psycopg.connect(
        host="postgres",
        dbname="capstone",
        user="test_admin",
        password=os.environ["TEST_DB_PASSWORD"],
        autocommit=True,
    ) as db:
        seed_database(db)
        async with httpx.AsyncClient(timeout=30) as client:
            await seed_documents(client)
            await check_data(client)
            await check_actions(client, db)
            await check_documents(client)
            await check_research(client)
            if os.getenv("LITELLM_KEY_AGENT"):
                await check_proxy()
                await check_approval_flow(client, db)
            if os.getenv("TEST_PROMETHEUS"):
                await check_scrapes(client)
        assert db.execute("SELECT count(*) FROM erp.credit_requests").fetchone() == (
            1 + bool(os.getenv("LITELLM_KEY_AGENT")),
        )
        print("Integration OK (isolated test, not CP4 sign-off)")


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", 8000), Fixtures)
    Thread(target=server.serve_forever, daemon=True).start()
    asyncio.run(main())
