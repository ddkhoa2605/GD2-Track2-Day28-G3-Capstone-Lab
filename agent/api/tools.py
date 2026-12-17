"""Approved MCP writes, local fixtures and the isolated sandbox client."""

import asyncio
import json
import os
from contextvars import ContextVar
from threading import Lock
from uuid import uuid4

import httpx
from approval import approval_credentials
from day28_auth import TOOL_ROLES
from day28_auth.approvals import HEADER
from day28_auth.rbac import DOCUMENT_NOT_VISIBLE
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from prometheus_client import Counter
from telemetry import tool_span

PERMISSIONS = TOOL_ROLES
WRITERS = PERMISSIONS["create_credit_request"]
DENIED = Counter("day28_agent_tool_denied_total", "Tool calls denied", ["tool", "role"])
CALLS = Counter("day28_agent_tool_calls_total", "Tool calls attempted after authorization", ["tool"])
for tool_name in PERMISSIONS:
    CALLS.labels(tool_name)
request_authorization: ContextVar[str] = ContextVar("request_authorization", default="")
READ_SERVERS = {
    **dict.fromkeys(("describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage"), "mcp_data"),
    **dict.fromkeys(("search_documents", "get_document"), "mcp_knowledge"),
}


class ToolUnavailable(Exception):
    pass


class DocumentAccessDenied(ToolUnavailable):
    """The document is outside the caller's view, including unknown IDs."""


async def submit_credit_request(args):
    credentials = approval_credentials.get()
    key = os.getenv("AGENT_LITELLM_KEY")
    if not credentials or not key:
        raise ToolUnavailable("Thiếu phê duyệt hoặc khóa LiteLLM")
    authorization, proof = credentials
    data = await gateway_call("mcp_actions", "create_credit_request", args, key, authorization, {
        f"x-mcp-mcp_actions-{HEADER}": proof,
    })
    return {"request_id": data["request_id"], "status": data["status"]}


async def gateway_call(server, tool, args, key, authorization, extra_headers=None):
    url = os.getenv("AGENT_LITELLM_URL", "http://litellm:4000").rstrip("/") + "/mcp"
    headers = {
        "x-litellm-api-key": f"Bearer {key}",
        "x-mcp-servers": server,
        f"x-mcp-{server}-authorization": authorization,
        **(extra_headers or {}),
    }
    async with (
        asyncio.timeout(30),
        httpx.AsyncClient(headers=headers, timeout=20) as client,
        streamable_http_client(url, http_client=client) as (receive, send, _),
        ClientSession(receive, send) as session,
    ):
        await session.initialize()
        names = {t.name for t in (await session.list_tools()).tools}
        name = next((candidate for candidate in (f"{server}-{tool}", tool) if candidate in names), None)
        if not name:
            raise ToolUnavailable(f"Gateway chưa cung cấp {tool}.")
        result = await session.call_tool(name, args)
        if not result.isError:
            data = result.structuredContent or json.loads(result.content[0].text)
            if not isinstance(data, dict):
                raise ToolUnavailable(f"Phản hồi của {tool} không hợp lệ.")
            return data

    # Check after the SDK closes its task groups so ExceptionGroup cannot
    # wrap a document denial and turn it into a transport error.
    if (
        tool == "get_document"
        and len(result.content) == 1
        and getattr(result.content[0], "text", None) == DOCUMENT_NOT_VISIBLE
    ):
        raise DocumentAccessDenied("Không thể truy cập tài liệu này.")
    raise ToolUnavailable(f"MCP từ chối hoặc không thực hiện được {tool}.")


def ask_research(question):
    token = os.getenv("A2A_TOKEN")
    if not token or not isinstance(question, str) or not question.strip():
        raise ToolUnavailable("Thiếu token A2A hoặc câu hỏi tra cứu.")
    url = os.getenv("RESEARCH_AGENT_URL", "http://research-agent:28111").rstrip("/") + "/"
    request_id = uuid4().hex
    try:
        response = httpx.post(url, headers={"Authorization": f"Bearer {token}"}, timeout=65, json={
            "jsonrpc": "2.0", "id": request_id, "method": "message/send",
            "params": {"message": {
                "messageId": request_id, "role": "user",
                "parts": [{"kind": "text", "text": question}],
            }},
        })
        response.raise_for_status()
        task = response.json()["result"]
        if task["status"]["state"] != "completed":
            raise ToolUnavailable("Research Agent chưa hoàn thành tra cứu.")
        artifacts = {artifact["name"]: artifact["parts"][0] for artifact in task["artifacts"]}
        return {"answer": artifacts["answer"]["text"], "sources": artifacts["sources"]["data"]["doc_ids"]}
    except (httpx.HTTPError, KeyError, TypeError, ValueError, IndexError) as exc:
        raise ToolUnavailable("Không nhận được kết quả hợp lệ từ Research Agent.") from exc


class Tools:
    def __init__(self, local_demo=False):
        self.local_demo = local_demo
        self.requests = {}
        self.lock = Lock()

    def sandbox(self, path, body=None):
        url = os.getenv("SANDBOX_URL")
        token = os.getenv("SANDBOX_TOKEN")
        if not url or not token:
            raise ToolUnavailable("Sandbox chưa cấu hình")
        try:
            with httpx.Client(base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=20) as client:
                response = client.get(path) if body is None else client.post(path, json=body)
                response.raise_for_status()
                return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ToolUnavailable("Sandbox chưa sẵn sàng hoặc yêu cầu bị từ chối") from exc

    def call(self, name, args):
        # Giới hạn nhãn theo danh sách RBAC. Lượt bị từ chối đã có bộ đếm riêng.
        if name in PERMISSIONS:
            CALLS.labels(name).inc()
        with tool_span(name):
            return self._call(name, args)

    def _call(self, name, args):
        if name == "run_python":
            return self.sandbox("/run", args)
        if name == "ask_research_agent" and not self.local_demo:
            return ask_research(args.get("question"))
        if name == "create_credit_request" and not self.local_demo:
            try:
                return asyncio.run(submit_credit_request(args))
            except (ExceptionGroup, TimeoutError, httpx.HTTPError, ValueError, KeyError) as exc:
                raise ToolUnavailable("Không xác nhận được kết quả từ MCP Actions.") from exc
        if not self.local_demo and name in READ_SERVERS:
            key = os.getenv("AGENT_LITELLM_KEY")
            authorization = request_authorization.get()
            if not key or not authorization:
                raise ToolUnavailable("Thiếu khóa LiteLLM hoặc danh tính người gọi.")
            try:
                return asyncio.run(gateway_call(READ_SERVERS[name], name, args, key, authorization))
            except (ExceptionGroup, TimeoutError, httpx.HTTPError, ValueError, KeyError, IndexError, AttributeError) as exc:
                raise ToolUnavailable(f"Không đọc được dữ liệu từ {name}.") from exc
        if not self.local_demo:
            raise ToolUnavailable("Công cụ thật chưa được kết nối")
        if name == "read_crm":
            return {"account_id": args.get("account_id") or "C-1001", "name": "Khách hàng mẫu", "region": "Miền Nam", "credit_vnd": 100_000_000}
        if name == "read_erp":
            return {"orders": [{"order_id": "DEMO-1"}]}
        if name == "create_credit_request":
            with self.lock:
                key = args["idempotency_key"]
                created = key not in self.requests
                request_id = self.requests.setdefault(key, f"R-{int(key, 16)}")
                return {"request_id": request_id, "status": "submitted", "created": created, "idempotent_replay": not created}
        raise ToolUnavailable(f"{name} chưa có dữ liệu giả")
