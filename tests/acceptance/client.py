"""Khách HTTP chỉ dùng thư viện chuẩn. Không ghi nội dung thô vào evidence."""

import base64
import json
import os
import re
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .checks import Failure, require

ROOT = Path(__file__).resolve().parents[2]
AGENT = "http://127.0.0.1:28101"
RESEARCH = "http://127.0.0.1:28111"
LANGFUSE = "http://127.0.0.1:28109/api/public"
TOOLS = {"describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage",
         "search_documents", "get_document", "create_credit_request", "run_python",
         "ask_research_agent"}


def settings(path=ROOT / ".env"):
    result = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                result[key.strip()] = value.strip().strip("\"'")
    result.update(os.environ)
    return result


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def http(base, path, body=None, auth=None, expected=200, timeout=120):
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = auth
    payload = None if body is None else json.dumps(body).encode()
    request = Request(base + path, data=payload, headers=headers)
    endpoint = path.partition("?")[0]
    try:
        with build_opener(ProxyHandler({}), LocalOnly()).open(request, timeout=timeout) as response:
            require(response.status == expected, f"{endpoint} HTTP {response.status}, cần {expected}")
            return json.load(response)
    except HTTPError as error:
        if error.code == expected:
            return None
        raise Failure(f"{endpoint} HTTP {error.code}, cần {expected}") from None
    except (URLError, TimeoutError, OSError, ValueError):
        raise Failure(f"{endpoint} không kết nối được, hết hạn hoặc JSON không hợp lệ") from None


def compose(*args):
    try:
        return subprocess.run(["docker", "compose", "--profile", "*", *args], cwd=ROOT,
                              capture_output=True, check=True, timeout=90).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        raise Failure(f"docker compose {args[0]} thất bại, kiểm tra profile và trạng thái service") from None


def restart_agent():
    compose("restart", "agent-api")
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            if http(AGENT, "/health", timeout=3).get("status") == "ok":
                return
        except Failure:
            pass
        time.sleep(2)
    raise Failure("agent-api chưa healthy sau restart")


def snapshot(env):
    sql = """SELECT coalesce(json_agg(r),'[]') FROM (
        SELECT id, account_id, requested_vnd, status, reason, idempotency_key FROM erp.credit_requests
    ) AS r"""
    output = compose("exec", "-T", "postgres", "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                     "-U", env.get("POSTGRES_USER", "postgres"), "-d", "capstone", "-c", sql)
    return {row["id"]: row for row in json.loads(output)}


class Client:
    def __init__(self, env):
        self.env = env
        self.tokens = {}
        self.secrets = {value for key, value in env.items()
                        if re.search(r"PASSWORD|TOKEN|SECRET|API_KEY|MASTER_KEY|ENCRYPTION_KEY", key)
                        and len(value) >= 8}
        self.calls = []
        self.sessions = {}

    def clean(self, text):
        require(not any(secret in text for secret in self.secrets)
                and not re.search(r"\bsk-[\w-]{12,}|Bearer\s+[\w.-]{12,}|\beyJ[\w-]+\.[\w-]+\.[\w-]+",
                                  text, re.I),
                "Có dấu hiệu lộ khóa hoặc token, đã ẩn nội dung")

    def auth(self, role):
        if role not in self.tokens:
            name = role.upper() + "_PASSWORD"
            require(self.env.get(name), "Thiếu " + name + " trong môi trường hoặc .env")
            login = http(AGENT, "/auth/login", {"username": role, "password": self.env[name]})
            require(login["role"] == role and login["access_token"], "JWT trả về sai vai trò")
            self.tokens[role] = "Bearer " + login["access_token"]
            self.secrets.add(login["access_token"])
        return self.tokens[role]

    def tool(self, tool, *, role="analyst", expected=200, **args):
        data = http(AGENT, "/tools/call", {"tool": tool, "args": args}, self.auth(role), expected)
        if expected == 200:
            require(data["tool"] == tool, "Sai công cụ đối chiếu")
            return data["result"]

    def chat(self, message=None, *, role="analyst", thread=None, approve=None, expected=200):
        path = "/chat" if approve is None else "/chat/resume"
        body = {"message": message} if approve is None else {"approve": approve}
        if thread:
            body["thread_id"] = thread
        result = http(AGENT, path, body, self.auth(role), expected)
        if expected != 200:
            return
        self.clean(json.dumps(result, ensure_ascii=False))
        tid = result["thread_id"]
        require(re.fullmatch(r"[\w.:-]{1,128}", tid) and (not thread or thread == tid), "Sai thread_id")
        for key in ("tool_calls", "denied_tools"):
            require(isinstance(result[key], list) and set(result[key]) <= TOOLS, f"{key} cần tên ngắn")
        self.calls.append({"role": role, "thread": tid, "tools": result["tool_calls"],
                           "denied": result["denied_tools"]})
        session = f"{role}:{tid}"
        self.sessions[session] = self.sessions.get(session, 0) + int(approve is None)
        require(result["status"] in ("done", "approval_required"), "Sai trạng thái chat")
        if result["status"] == "done":
            require(isinstance(result["answer"], str) and result["answer"].strip(), "Câu trả lời rỗng")
        return result

    def thread(self, thread, role="analyst", expected=200):
        return http(AGENT, "/threads/" + quote(thread, safe=""), auth=self.auth(role), expected=expected)

    def verify_traces(self, wait_seconds):
        public, secret = (self.env.get("LANGFUSE_" + k + "_KEY") for k in ("PUBLIC", "SECRET"))
        require(public and secret, "Thiếu LANGFUSE_PUBLIC_KEY hoặc LANGFUSE_SECRET_KEY")
        auth = "Basic " + base64.b64encode(f"{public}:{secret}".encode()).decode()
        deadline = time.monotonic() + wait_seconds
        pending = dict(self.sessions)
        while pending:
            for session, turns in list(pending.items()):
                query = urlencode({"sessionId": session, "name": "agent-chat", "limit": 50})
                traces = http(LANGFUSE, "/traces?" + query, auth=auth, timeout=8)["data"]
                ids = {t["id"] for t in traces if t["name"] == "agent-chat" and t["sessionId"] == session}
                if len(ids) < turns:
                    continue
                for trace_id in ids:
                    detail = http(LANGFUSE, "/traces/" + quote(trace_id, safe=""), auth=auth, timeout=8)
                    self.clean(json.dumps(detail, ensure_ascii=False))
                    if any(obs.get("type") == "TOOL" or re.search(r"tool|%s" % "|".join(TOOLS),
                                                                  obs.get("name") or "", re.I)
                           for obs in detail.get("observations", [])):
                        del pending[session]
                        break
            if pending:
                require(time.monotonic() < deadline, "Thiếu trace agent-chat hoặc span tool theo session")
                time.sleep(2)
