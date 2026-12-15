#!/usr/bin/env python3
"""make verify: tự kiểm từng chặng CP1..CP6 (guides/PHASES.md) bằng lời gọi thật vào hệ đang chạy.

Dùng:  python scripts/verify.py            # mọi chặng
       python scripts/verify.py cp1 cp4    # chọn chặng
Thoát 0 khi mọi phép kiểm đạt, 1 nếu có FAIL. Chỉ dùng thư viện chuẩn; không in khóa/token.
Lưu ý: chặng chưa dựng (service chưa chạy) được tính là FAIL, không phải SKIP.
"""
import json, os, subprocess, sys, time, urllib.error, urllib.request

sys.stdout.reconfigure(encoding="utf-8")
H = "http://127.0.0.1"
PORTS = dict(agent=28101, airflow=28102, minio=28103, grafana=28105, prometheus=28106, qdrant=28107,
             litellm=28108, langfuse=28109, research=28111, mcp_data=28112, mcp_knowledge=28113,
             mcp_actions=28114, connect=28115, pipeline=28116)
results = []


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


def http(method, svc, path, body=None, headers=None, timeout=60):
    """Trả (status, json|text). Không ném lỗi mạng: status 0 nếu không kết nối được."""
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(f"{H}:{PORTS[svc]}{path}", data=data, headers=h, method=method)
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
        status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    except Exception as e:
        return 0, str(e)
    try:
        return status, json.loads(raw)
    except Exception:
        return status, raw.decode("utf-8", "replace")


def bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


def sh(*cmd, timeout=60):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).strip()


def psql(sql, db="capstone"):
    return sh("docker", "compose", "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", db, "-tAc", sql)


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail and not ok else ""))


def login(user):
    pw = env("ANALYST_PASSWORD" if user == "analyst" else "VIEWER_PASSWORD")
    s, j = http("POST", "agent", "/auth/login", {"username": user, "password": pw})
    return j.get("access_token") if s == 200 and isinstance(j, dict) else None


def cp1():
    print("CP1 · Core")
    rc, out = sh("docker", "compose", "exec", "-T", "postgres", "pg_isready", "-U", "postgres")
    check("postgres pg_isready", rc == 0, out)
    rc, out = psql("select extname from pg_extension where extname='vector'")
    check("extension vector", out == "vector", out)
    rc, out = psql("show wal_level")
    check("wal_level=logical", out == "logical", out)
    rc, out = psql("select string_agg(datname,',' order by datname) from pg_database")
    for db in ("capstone", "airflow", "litellm", "langfuse", "agent"):
        check(f"database {db}", db in out.split(","), out)
    s, _ = http("GET", "qdrant", "/collections")
    check("qdrant thiếu api-key -> 401", s == 401, s)
    s, _ = http("GET", "qdrant", "/collections", headers={"api-key": env("QDRANT_API_KEY")})
    check("qdrant có api-key -> 200", s == 200, s)
    s, _ = http("GET", "minio", "/minio/health/live")
    check("minio live", s == 200, s)
    s, _ = http("GET", "litellm", "/health/liveliness")
    check("litellm /health/liveliness", s == 200, s)
    s, _ = http("POST", "litellm", "/v1/chat/completions", {"model": "llm", "messages": []},
                bearer("sai-key"))
    check("litellm key sai -> 401", s == 401, s)
    key = {"Authorization": f"Bearer {env('LITELLM_MASTER_KEY')}"}
    s, j = http("POST", "litellm", "/v1/chat/completions",
                {"model": "llm", "max_tokens": 256, "messages": [{"role": "user", "content": "Trả lời đúng một từ: xin chào"}]}, key)
    txt = j["choices"][0]["message"].get("content") if s == 200 and isinstance(j, dict) else None
    check("chat qua alias llm có câu trả lời", bool(txt), s)
    # Tool calling (yêu cầu của agent-api): dùng virtual key agent-api nếu đã bootstrap, đồng thời kiểm key đó dùng được
    akey = env("LITELLM_KEY_AGENT")
    tools = [{"type": "function", "function": {
        "name": "read_crm", "description": "Đọc thông tin khách hàng trong CRM theo mã.",
        "parameters": {"type": "object", "properties": {"account_id": {"type": "string"}},
                       "required": ["account_id"]}}}]
    q = {"model": "llm", "max_tokens": 256, "tools": tools,
         "messages": [{"role": "user", "content": "Hạn mức tín dụng của C-1001 là bao nhiêu?"}]}
    s, j = http("POST", "litellm", "/v1/chat/completions", q, bearer(akey))
    calls = (j["choices"][0]["message"].get("tool_calls") or []) if s == 200 and isinstance(j, dict) else []
    arg = json.loads(calls[0]["function"]["arguments"]).get("account_id") if calls else None
    check("tool calling: gọi read_crm đúng tham số (virtual key agent-api)",
          bool(calls) and calls[0]["function"]["name"] == "read_crm" and arg == "C-1001",
          f"{s} (đã chạy infra/litellm/bootstrap.py chưa?) calls={len(calls)}")
    if calls:
        msg = j["choices"][0]["message"]
        q["messages"] += [msg, {"role": "tool", "tool_call_id": calls[0]["id"],
                                "content": json.dumps({"id": "C-1001", "credit_vnd": 400000000})}]
        s, j2 = http("POST", "litellm", "/v1/chat/completions", q, bearer(akey))
        ans = j2["choices"][0]["message"].get("content") if s == 200 and isinstance(j2, dict) else ""
        check("tool calling: trả lời dùng kết quả tool (400.000.000)",
              bool(ans) and ("400.000.000" in ans or "400000000" in ans or "400 triệu" in ans), f"{s} {str(ans)[:80]}")
    s, j = http("POST", "litellm", "/v1/embeddings", {"model": "embed", "input": "hạn mức tín dụng"}, key)
    dim = len(j["data"][0]["embedding"]) if s == 200 and isinstance(j, dict) else None
    check("embed trả vector 384 chiều", dim == 384, f"{s} dim={dim}")
    s, t = http("GET", "litellm", "/metrics/")
    check("litellm /metrics/ có litellm_*", s == 200 and "litellm_" in str(t), s)


def cp2():
    print("CP2 · Dữ liệu và CDC")
    rc, out = psql("select count(*) from crm.accounts")
    check("crm.accounts >= 200 dòng", out.isdigit() and int(out) >= 200, out)
    rc, out = psql("select count(*) from erp.orders")
    check("erp.orders >= 2000 dòng", out.isdigit() and int(out) >= 2000, out)
    rc, out = psql("select count(*) from erp.credit_requests")
    check("erp.credit_requests >= 300 dòng", out.isdigit() and int(out) >= 300, out)
    rc, out = psql("select count(*) from pg_publication_tables where pubname='day28_publication'")
    check("day28_publication đủ 3 bảng", out == "3", out)
    s, j = http("GET", "connect", "/connectors?expand=status")
    states = [(c["status"]["connector"]["state"], [t["state"] for t in c["status"]["tasks"]])
              for c in j.values()] if s == 200 and isinstance(j, dict) else []
    check("Debezium connector + task RUNNING", bool(states) and all(
        c == "RUNNING" and t and all(x == "RUNNING" for x in t) for c, t in states), states or s)
    rc, out = sh("docker", "compose", "exec", "-T", "kafka", "/opt/kafka/bin/kafka-topics.sh",
                 "--bootstrap-server", "localhost:9092", "--list")
    for t in ("vin.crm.accounts", "vin.erp.orders", "vin.erp.credit_requests"):
        check(f"topic {t}", t in out.split(), "")


def cp3():
    print("CP3 · Lakehouse + Airflow")
    tok = bearer(env("PIPELINE_TOKEN"))
    s, j = http("GET", "pipeline", "/publication", headers=tok)
    ver = j.get("gold_version") if s == 200 and isinstance(j, dict) else None
    check("pipeline /publication có gold_version", ver is not None, s)
    s, j = http("GET", "pipeline", "/tables", headers=tok)
    check("pipeline /tables", s == 200, s)
    s, j = http("GET", "pipeline", "/gold/region_summary", headers=tok)
    check("gold region_summary", s == 200, s)
    s, j = http("GET", "pipeline", "/lineage/events?limit=5", headers=tok)
    check("lineage events", s == 200, s)
    s, j = http("GET", "airflow", "/health")
    sch = j.get("scheduler", {}).get("status") if s == 200 and isinstance(j, dict) else None
    check("airflow scheduler healthy", sch == "healthy", s)
    s, j = http("GET", "qdrant", "/collections/docs", headers={"api-key": env("QDRANT_API_KEY")})
    size = None
    if s == 200 and isinstance(j, dict):
        vec = j["result"]["config"]["params"]["vectors"]
        size = vec.get("size") if "size" in vec else None
    check("qdrant collection docs, vector 384", size == 384, f"{s} size={size}")
    s, j = http("POST", "litellm", "/v1/embeddings",
                {"model": "embed", "input": "Ai được phê duyệt hạn mức tín dụng?"},
                bearer(env("LITELLM_MASTER_KEY")))
    if s == 200 and isinstance(j, dict):
        vec = j["data"][0]["embedding"]
        s2, r = http("POST", "qdrant", "/collections/docs/points/search",
                     {"vector": vec, "limit": 3, "with_payload": True}, {"api-key": env("QDRANT_API_KEY")})
        hits = r.get("result", []) if s2 == 200 and isinstance(r, dict) else []
        check("tìm kiếm ngữ nghĩa trả kết quả", bool(hits), s2)
    else:
        check("tìm kiếm ngữ nghĩa trả kết quả", False, f"embed {s}")


def cp4():
    print("CP4 · Gateway, MCP, A2A")
    for svc in ("mcp_data", "mcp_knowledge", "mcp_actions", "research"):
        s, _ = http("GET", svc, "/health")
        check(f"{svc} /health", s == 200, s)
    viewer, analyst = login("viewer"), login("analyst")
    check("login viewer + analyst", viewer and analyst, "")
    if not (viewer and analyst):
        return
    s, _ = http("POST", "agent", "/tools/call", {"tool": "read_crm", "args": {"limit": 1}}, bearer(viewer))
    check("viewer read_crm -> 200", s == 200, s)
    s, _ = http("POST", "agent", "/tools/call", {"tool": "read_erp", "args": {"limit": 1}}, bearer(viewer))
    check("viewer read_erp -> 403 (backend)", s == 403, s)
    s, _ = http("POST", "agent", "/tools/call", {"tool": "read_erp", "args": {"limit": 1}}, bearer(analyst))
    check("analyst read_erp -> 200", s == 200, s)
    s, _ = http("POST", "agent", "/tools/call", {"tool": "khong_ton_tai", "args": {}}, bearer(analyst))
    check("tool lạ -> 404", s == 404, s)
    s, _ = http("POST", "agent", "/tools/call",
                {"tool": "create_credit_request", "args": {"account_id": "x", "requested_vnd": 1, "reason": "x",
                                                         "idempotency_key": "verify-viewer"}}, bearer(viewer))
    check("viewer create_credit_request -> 403", s == 403, s)
    s, j = http("GET", "research", "/.well-known/agent-card.json")
    check("agent card công khai", s == 200 and isinstance(j, dict) and j.get("name"), s)
    s, _ = http("POST", "research", "/", {"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {}})
    check("A2A thiếu token bị từ chối", s in (401, 403), s)


def cp5():
    print("CP5 · Agent")
    s, j = http("GET", "agent", "/health")
    check("agent-api /health", s == 200 and isinstance(j, dict) and j.get("status") == "ok", s)
    s, _ = http("POST", "agent", "/auth/login", {"username": "analyst", "password": "sai"})
    check("login sai -> 401", s == 401, s)
    analyst = login("analyst")
    check("login analyst", bool(analyst), "")
    if not analyst:
        return
    s, j = http("GET", "agent", "/sandbox/probe", headers=bearer(analyst))
    check("sandbox probe có runtime", s == 200 and isinstance(j, dict) and j.get("runtime"), s)
    s, j = http("POST", "agent", "/chat", {"message": "Liệt kê 1 khách hàng ở CRM"}, bearer(analyst), timeout=120)
    ok = s == 200 and isinstance(j, dict) and j.get("thread_id") and j.get("answer")
    check("/chat trả thread_id + answer", ok, s)
    if ok:
        s, j2 = http("GET", "agent", f"/threads/{j['thread_id']}", headers=bearer(analyst))
        check("GET /threads/{id}", s == 200, s)
        viewer = login("viewer")
        s, _ = http("GET", "agent", f"/threads/{j['thread_id']}", headers=bearer(viewer))
        check("thread người khác -> 404", s == 404, s)
    print("  (10 case chấp nhận đầy đủ: make test)")


def cp6():
    print("CP6 · Quan sát")
    s, j = http("GET", "prometheus", "/api/v1/targets")
    ts = j["data"]["activeTargets"] if s == 200 and isinstance(j, dict) else []
    up = sum(1 for t in ts if t["health"] == "up")
    check("Prometheus 10/10 target up", len(ts) >= 10 and up == len(ts), f"up={up}/{len(ts)}")
    s, j = http("GET", "prometheus", "/api/v1/rules")
    rules = [r["name"] for g in j["data"]["groups"] for r in g["rules"]] if s == 200 and isinstance(j, dict) else []
    for need in ("PipelineStalled", "PipelineErrors", "ScrapeDown"):
        check(f"SLO rule {need}", need in rules, "")
    s, j = http("GET", "grafana", "/api/health")
    check("grafana /api/health", s == 200, s)
    s, _ = http("GET", "langfuse", "/api/public/health")
    check("langfuse /api/public/health", s == 200, s)


STAGES = dict(cp1=cp1, cp2=cp2, cp3=cp3, cp4=cp4, cp5=cp5, cp6=cp6)


def main():
    want = [a.lower() for a in sys.argv[1:]] or list(STAGES)
    bad = [w for w in want if w not in STAGES]
    if bad:
        print("Chặng không hợp lệ:", ", ".join(bad), "(dùng cp1..cp6)"); return 2
    t0 = time.time()
    for w in want:
        try:
            STAGES[w]()
        except Exception as e:  # lỗi bất ngờ trong một chặng không được che các chặng sau
            check(f"{w} chạy được", False, f"{type(e).__name__}: {e}")
    fails = results.count(False)
    print(f"\nTổng: {results.count(True)} PASS, {fails} FAIL ({time.time() - t0:.0f}s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
