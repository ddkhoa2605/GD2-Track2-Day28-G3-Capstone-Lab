#!/usr/bin/env python3
"""Tạo virtual key riêng cho từng service (có ngân sách), idempotent.

Giá trị key do scripts/init-env.sh sinh trong .env (LITELLM_KEY_*); bootstrap chỉ đăng ký vào LiteLLM
nếu chưa tồn tại. Chạy sau khi litellm healthy: python3 infra/litellm/bootstrap.py
"""
import hashlib, json, os, sys, urllib.error, urllib.request

BASE = os.environ.get("LITELLM_URL", "http://127.0.0.1:28108")
# (biến .env, alias, model được phép, ngân sách USD). Ngân sách tham khảo theo docs/SERVICES.md.
KEYS = [
    ("LITELLM_KEY_AGENT", "agent-api", ["llm", "embed"], 1.0),
    ("LITELLM_KEY_RESEARCH", "research-agent", ["llm", "embed"], 0.5),
    ("LITELLM_KEY_PIPELINE", "pipeline", ["embed"], 1.0),
    ("LITELLM_KEY_KNOWLEDGE", "mcp-knowledge", ["embed"], 1.0),
]
AGENT_MCP_SERVERS = ["mcp_data", "mcp_knowledge", "mcp_actions"]


def env(name):
    if os.environ.get(name):
        return os.environ[name]
    try:
        for line in open(".env", encoding="utf-8"):
            if line.startswith(name + "="):
                return line.strip().split("=", 1)[1]
    except FileNotFoundError:
        pass
    return ""


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {env('LITELLM_MASTER_KEY')}",
                                          "Content-Type": "application/json"})
    try:
        r = urllib.request.urlopen(req, timeout=30)
        return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}


def main():
    if not env("LITELLM_MASTER_KEY"):
        print("Thiếu LITELLM_MASTER_KEY (chạy scripts/init-env.sh)"); return 1
    rc = 0
    for var, alias, models, budget in KEYS:
        key = env(var)
        if not key.startswith("sk-"):
            print(f"[LỖI] {var} thiếu hoặc không bắt đầu bằng sk- (chạy scripts/init-env.sh)"); rc = 1; continue
        digest = hashlib.sha256(key.encode()).hexdigest()
        s, data = call("GET", "/key/info?key=" + digest)
        if s == 200:
            info = data.get("info") or {}
            if alias == "agent-api" and info.get("key_alias") == alias:
                grants = info.get("object_permission") or {}
                servers = grants.get("mcp_servers") or []
                if not set(AGENT_MCP_SERVERS).issubset(servers):
                    if servers:
                        print("[LỖI] agent-api đã có quyền MCP riêng, kiểm tra cấu hình thủ công")
                        return 1
                    s, _ = call("POST", "/key/update", {
                        "key": key, "object_permission": {"mcp_servers": AGENT_MCP_SERVERS},
                    })
                    if s != 200:
                        print(f"[LỖI] agent-api: cập nhật quyền MCP HTTP {s}")
                        return 1
                    print("[đã cập nhật] agent-api: quyền MCP")
            print(f"[có sẵn] {alias}"); continue
        if s != 404:
            print(f"[LỖI] {alias}: tra cứu key HTTP {s}"); rc = 1; continue
        body = {"key": key, "key_alias": alias, "models": models,
                "max_budget": budget, "metadata": {"service": alias}}
        if alias == "agent-api":
            body["object_permission"] = {"mcp_servers": AGENT_MCP_SERVERS}
        s, _ = call("POST", "/key/generate", body)
        if s == 200:
            print(f"[đã tạo] {alias} (ngân sách {budget} USD, models {models})")
        else:
            print(f"[LỖI] {alias}: HTTP {s}"); rc = 1
    return rc


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
