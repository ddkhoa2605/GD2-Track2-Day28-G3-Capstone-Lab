import asyncio
import importlib
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import types
from contextlib import ExitStack
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import psycopg
import uvicorn
from psycopg import sql
from psycopg.rows import dict_row

for relative in ("tests", "data", "gateway", "agent/sandbox", "agent/api"):
    sys.path.insert(0, str(Path(relative).resolve()))

from acceptance import cases, client as qa
from generator.generate import FILES, generate


def setting(path, key):
    return next(line.partition("=")[2].strip().strip('"').strip("'")
                for line in Path(path).read_text(encoding="utf-8").splitlines() if line.startswith(key + "="))


def wait_ready(check):
    for _ in range(50):
        try:
            check()
            return
        except (httpx.HTTPError, psycopg.OperationalError):
            time.sleep(0.4)
    check()


def config():
    password = secrets.token_hex(24)
    admin_base = f"postgresql://postgres:{os.environ['POSTGRES_PASSWORD']}@127.0.0.1:{os.environ['CP5_PG_PORT']}"
    def setup_db():
        with psycopg.connect(admin_base + "/postgres", autocommit=True, connect_timeout=2) as conn:
            for role in ("cdc", "ingest", "agent_app", "agent_state"):
                conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role), sql.Literal(password)))
            conn.execute("CREATE DATABASE capstone")
            conn.execute("CREATE DATABASE agent OWNER agent_state")
    wait_ready(setup_db)
    capstone = admin_base + "/capstone"
    with psycopg.connect(capstone) as conn:
        for file in ("10-schema.sql", "30-grants.sql"):
            conn.execute((Path("data/sql") / file).read_text(encoding="utf-8"))
        data = generate(28, "2026-12-15")
        for table, key in (("crm.accounts", "accounts"), ("erp.orders", "orders"), ("erp.credit_requests", "credit_requests")):
            columns = FILES[key]
            with conn.cursor().copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN") as copy:
                for record in data[key]:
                    copy.write_row([record[col] for col in columns])
    qdrant = "http://127.0.0.1:" + os.environ["CP5_QDRANT_PORT"]
    wait_ready(lambda: httpx.get(qdrant + "/collections", timeout=2).raise_for_status())
    httpx.put(qdrant + "/collections/docs", json={"vectors":{"size":384,"distance":"Cosine"}}).raise_for_status()
    docs = json.loads(Path("data/generator/documents.json").read_text(encoding="utf-8"))
    if os.getenv("CP5_CASES") == "2":
        docs, vectors = [], []
    else:
        docs = [next(doc for doc in docs if doc["id"] == "DOC-VENDOR-07")]
        vectors = [{"embedding":[1.0]+[0.0]*383}]
    if docs:
        httpx.put(qdrant + "/collections/docs/points?wait=true", json={"points":[
            {"id":i+1,"vector":vector["embedding"],"payload":{**doc,"doc_id":doc["id"]}}
            for i,(doc,vector) in enumerate(zip(docs,vectors,strict=True))
        ]}).raise_for_status()
    os.environ.update(PGHOST="127.0.0.1", PGPORT=os.environ["CP5_PG_PORT"], APP_DB_PASSWORD=password,
                      PGUSER="ingest", PGPASSWORD=password, PGDATABASE="capstone",
                      AGENT_CHECKPOINT_DSN=f"postgresql://agent_state:{password}@127.0.0.1:{os.environ['CP5_PG_PORT']}/agent",
                      JWT_SECRET=secrets.token_hex(24), APPROVAL_SECRET=secrets.token_hex(24),
                      ANALYST_PASSWORD=secrets.token_hex(20), VIEWER_PASSWORD=secrets.token_hex(20),
                      SANDBOX_TOKEN=secrets.token_hex(20), QDRANT_URL=qdrant, QDRANT_API_KEY="local-isolated",
                      AGENT_LOCAL_DEMO="0", AGENT_LITELLM_KEY="isolated-relay",
                      LANGFUSE_PUBLIC_KEY="", LANGFUSE_SECRET_KEY="")
    return capstone


def load_gold():
    from pipeline import bronze, contract, gold, lineage, metrics, publish, silver
    from pipeline.lake import Lake

    lake_dir = (Path(".work") / ("cp5-lake-" + secrets.token_hex(5))).resolve()
    os.environ["LAKE_URI"] = lake_dir.as_posix()
    data = generate(28, "2026-12-15")
    lake = Lake(os.environ["LAKE_URI"])
    messages = [
        (topic, offset, json.dumps({"id": row["id"]}).encode(), json.dumps({
            "op": "r", "before": None, "after": row,
            "source": {"ts_ms": int(time.time() * 1000)},
        }, default=lambda value: value.isoformat()).encode())
        for topic, table in zip(bronze.TOPICS, ("accounts", "orders", "credit_requests"), strict=True)
        for offset, row in enumerate(data[table])
    ]
    offsets = {topic: len(data[table])-1 for topic,table in zip(bronze.TOPICS, ("accounts","orders","credit_requests"),strict=True)}
    with lineage.track(lake, "bronze", "cp5-isolated-seed-28") as execution:
        bronze.run(lake, execution, contract.load("silver")[1], metrics, lambda _: (messages,offsets))
    for name, step in (("silver", silver.run),("contract", lambda lake, run: contract.run(lake,run,metrics)),
                       ("gold", gold.run),("publish", publish.run)):
        with lineage.track(lake, name, "cp5-isolated-seed-28") as execution:
            step(lake, execution)
    assert lake.get_json("manifests/latest.json")["accounts"] == len(data["accounts"])


class Service:
    def __init__(self, app, port=0):
        self.app = app
        self.port = port
        self.start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def start(self):
        self.socket = socket.create_server(("127.0.0.1", self.port))
        self.port = self.socket.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(self.app, access_log=False, log_level="error"))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets":[self.socket]}, daemon=True)
        self.thread.start()
        for _ in range(100):
            if self.server.started:
                return
            if not self.thread.is_alive():
                break
            time.sleep(0.05)
        raise RuntimeError("ASGI service did not start")

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=12)
        self.socket.close()
        if self.thread.is_alive():
            raise RuntimeError("ASGI service did not stop")

    def restart(self):
        self.stop()
        self.start()


def run():
    output = Path(f".work/cp5-local-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json")
    print(f"Result file: {output}", flush=True)
    selected = tuple(int(value) for value in os.getenv("CP5_CASES", "1,4,6,7,8,10").split(","))
    if set(selected) - {1, 2, 4, 6, 7, 8, 10}:
        raise ValueError("This isolated harness only supports cases 1, 2, 4, 6, 7, 8 and 10")
    def snapshot(_=None):
        with psycopg.connect(capstone, row_factory=dict_row) as conn:
            rows = conn.execute("select id, account_id, requested_vnd, status, reason, idempotency_key from erp.credit_requests").fetchall()
        return {row["id"]:row for row in rows}

    local_model = os.getenv("CP5_OLLAMA_MODEL")
    if 10 in selected and not local_model:
        raise ValueError("Case 10 requires CP5_OLLAMA_MODEL on the loopback Ollama endpoint")
    if selected == (4,):
        model, key, model_url = "", "", ""
    elif local_model:
        model, key, model_url = local_model, "", "http://127.0.0.1:11434/v1/chat/completions"
    else:
        configured_model = setting(".env", "LLM_MODEL")
        if not configured_model.startswith("openai/"):
            raise ValueError("Use an openai/ model or configure CP5_OLLAMA_MODEL")
        model, key = configured_model.split("/", 1)[1], setting(".llm.env", "LLM_API_KEY")
        model_url = "https://api.openai.com/v1/chat/completions"
    capstone = config()
    routes = {}
    class Relay(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            payload = self.rfile.read(length)
            if self.path == "/v1/chat/completions":
                if not model_url:
                    self.send_error(503)
                    return
                body = json.loads(payload)
                body["model"] = model
                body["max_tokens" if local_model else "max_completion_tokens"] = 1000
                headers = {"Authorization": "Bearer "+key} if key else {}
                response = httpx.post(model_url, headers=headers, json=body, timeout=25)
            else:
                server = self.headers["x-mcp-servers"]
                forwarded = {k:self.headers[k] for k in ("Accept","Content-Type","MCP-Protocol-Version") if k in self.headers}
                forwarded["Authorization"] = self.headers[f"x-mcp-{server}-authorization"]
                if f"x-mcp-{server}-x-day28-approval" in self.headers:
                    forwarded["x-day28-approval"] = self.headers[f"x-mcp-{server}-x-day28-approval"]
                response = httpx.post(routes[server]+"/mcp", headers=forwarded, content=payload, timeout=20)
            self.send_response(response.status_code)
            self.send_header("Content-Type", response.headers.get("Content-Type","application/json"))
            self.send_header("Content-Length", str(len(response.content)))
            self.end_headers()
            self.wfile.write(response.content)

        def do_GET(self):
            self.send_error(405)

        def log_message(self, *args):
            pass

    with ExitStack() as cleanup:
        if 2 in selected:
            load_gold()
            os.environ["PIPELINE_TOKEN"] = secrets.token_hex(24)
            pipeline = Service(importlib.import_module("pipeline.main").app)
            cleanup.callback(pipeline.stop)
            os.environ["PIPELINE_URL"] = pipeline.url
        for alias, module in (("mcp_data","mcp-data.server"),("mcp_actions","mcp-actions.server"),("mcp_knowledge","mcp-knowledge.server")):
            service = Service(importlib.import_module(module).app)
            cleanup.callback(service.stop)
            routes[alias] = service.url
        from importlib.util import module_from_spec, spec_from_file_location
        spec = spec_from_file_location("cp5_sandbox_app", "agent/sandbox/main.py")
        sandbox_module = module_from_spec(spec)
        spec.loader.exec_module(sandbox_module)
        sandbox = Service(sandbox_module.app)
        cleanup.callback(sandbox.stop)
        os.environ["SANDBOX_URL"] = sandbox.url
        relay = cleanup.enter_context(ThreadingHTTPServer(("127.0.0.1",0), Relay))
        threading.Thread(target=relay.serve_forever, daemon=True).start()
        cleanup.callback(relay.shutdown)
        os.environ["AGENT_LITELLM_URL"] = f"http://127.0.0.1:{relay.server_port}"
        os.environ["LITELLM_URL"] = os.environ["AGENT_LITELLM_URL"]
        os.environ["LITELLM_VIRTUAL_KEY"] = "isolated-relay"
        spec = spec_from_file_location("cp5_agent_app", "agent/api/main.py")
        agent_module = module_from_spec(spec)
        spec.loader.exec_module(agent_module)
        agent = Service(agent_module.app)
        cleanup.callback(agent.stop)
        qa.AGENT = cases.AGENT = agent.url
        cases.snapshot = snapshot
        cases.restart_agent = agent.restart

        class RecordingClient(qa.Client):
            def chat(self, *args, **kwargs):
                before = snapshot()
                restarted = (
                    self.restart_pending
                    and kwargs.get("approve") is True
                    and kwargs.get("role", "analyst") == "analyst"
                )
                if restarted:
                    thread = kwargs["thread"]
                    checkpoint = self.thread(thread)["checkpoint_id"]
                    agent.restart()
                    assert self.thread(thread)["checkpoint_id"] == checkpoint
                    assert snapshot() == before
                    self.restart_pending = False
                result = super().chat(*args, **kwargs)
                after = snapshot()
                entry = dict(self.calls[-1]) if result else {
                    "role": kwargs.get("role"), "thread": kwargs.get("thread"), "tools": [], "denied": [],
                }
                entry.update(status=result["status"] if result else f"HTTP {kwargs['expected']}",
                             erp_before=len(before), erp_after=len(after),
                             erp_added={k:after[k]["status"] for k in after.keys()-before.keys()})
                if restarted:
                    entry["checkpoint_preserved_before_approval"] = True
                if result and "create_credit_request" in result["tool_calls"]:
                    request_ids = re.findall(r"\bR-\d+\b", result.get("answer", ""))
                    if request_ids:
                        entry["request_ids"] = request_ids
                self.details.append(entry)
                return result

        args = types.SimpleNamespace(seed=28, account_id=None, amount=None, document_id="DOC-VENDOR-07",
                                     policy_id="DOC-CREDIT-01",caps_id="DOC-CREDIT-02")
        summary = []
        for index in selected:
            fn=cases.CASES[index-1]
            api=RecordingClient(os.environ)
            api.details=[]
            api.restart_pending = index == 4 and os.getenv("CP5_RESTART_PENDING") == "1"
            before=snapshot()
            try:
                fn(cases.Cases(api,args,"cp5-isolated"))
                if index != 4:
                    assert snapshot() == before, "ERP changed unexpectedly"
                status, error = "PASS", ""
            except qa.Failure as exc:
                status, error = "FAIL", str(exc)
            except Exception as exc:
                status, error = "FAIL", type(exc).__name__
            summary.append({"case":index,"name":fn.__name__,"status":status,"error":error,
                            "calls":api.details,"erp_start":len(before),"erp_end":len(snapshot())})
            print(f"{index:02} {fn.__name__} {status} {error}",flush=True)
            output.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
        return int(any(case["status"] != "PASS" for case in summary))


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    raise SystemExit(run())
