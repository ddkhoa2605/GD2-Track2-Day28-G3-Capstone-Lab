"""Approved MCP writes, local fixtures and the isolated sandbox client."""

import asyncio
import json
import os
from threading import Lock

import httpx
from approval import approval_credentials
from day28_auth import TOOL_ROLES
from day28_auth.approvals import HEADER
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from prometheus_client import Counter

PERMISSIONS = TOOL_ROLES
WRITERS = PERMISSIONS["create_credit_request"]
DENIED = Counter("day28_agent_tool_denied_total", "Tool calls denied", ["tool", "role"])


class ToolUnavailable(Exception):
    pass


async def submit_credit_request(args):
    credentials = approval_credentials.get()
    key = os.getenv("AGENT_LITELLM_KEY")
    if not credentials or not key:
        raise ToolUnavailable("Thiếu phê duyệt hoặc khóa LiteLLM")
    authorization, proof = credentials
    url = os.getenv("AGENT_LITELLM_URL", "http://litellm:4000").rstrip("/") + "/mcp"
    headers = {
        "x-litellm-api-key": f"Bearer {key}",
        "x-mcp-servers": "mcp_actions",
        "x-mcp-mcp_actions-authorization": authorization,
        f"x-mcp-mcp_actions-{HEADER}": proof,
    }
    async with (
        asyncio.timeout(30),
        httpx.AsyncClient(headers=headers, timeout=20) as client,
        streamable_http_client(url, http_client=client) as (receive, send, _),
        ClientSession(receive, send) as session,
    ):
        await session.initialize()
        names = {t.name for t in (await session.list_tools()).tools}
        name = next((candidate for candidate in ("mcp_actions-create_credit_request",
                     "create_credit_request") if candidate in names), None)
        if not name:
            raise ToolUnavailable("Chưa tìm thấy MCP Actions")
        result = await session.call_tool(name, args)
        if result.isError:
            raise ToolUnavailable("MCP Actions từ chối yêu cầu")
        data = result.structuredContent or json.loads(result.content[0].text)
        return {"request_id": data["request_id"], "status": data["status"]}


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
        if name == "run_python":
            return self.sandbox("/run", args)
        if name == "create_credit_request" and not self.local_demo:
            try:
                return asyncio.run(submit_credit_request(args))
            except (ExceptionGroup, TimeoutError, httpx.HTTPError, ValueError, KeyError) as exc:
                raise ToolUnavailable("Không xác nhận được kết quả từ MCP Actions.") from exc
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
