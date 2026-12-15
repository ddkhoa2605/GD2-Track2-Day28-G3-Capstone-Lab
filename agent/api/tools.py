"""Local fixtures and the isolated sandbox client."""

import os
from threading import Lock

import httpx
from prometheus_client import Counter

HUMANS = frozenset({"viewer", "analyst", "admin"})
WRITERS = frozenset({"analyst", "admin"})
PERMISSIONS = {
    "describe_dataset": HUMANS | {"research"},
    "read_crm": HUMANS,
    "read_erp": WRITERS,
    "query_gold": HUMANS,
    "get_lineage": HUMANS,
    "search_documents": HUMANS | {"research"},
    "get_document": HUMANS | {"research"},
    "create_credit_request": WRITERS,
    "run_python": HUMANS,
    "ask_research_agent": WRITERS,
}
DENIED = Counter("day28_agent_tool_denied_total", "Tool calls denied", ["tool", "role"])


class ToolUnavailable(Exception):
    pass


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
                return dict(request_id=request_id, status="submitted", created=created, idempotent_replay=not created)
        raise ToolUnavailable(f"{name} chưa có dữ liệu giả")
