import os
from contextlib import ExitStack, asynccontextmanager
from threading import Lock, Thread
from time import perf_counter, time_ns
from typing import Annotated, Literal
from uuid import uuid4

from approval import approved_request
from auth import authenticate, caller
from config import checkpoint_dsn
from day28_auth.approvals import ApprovalConfigurationError
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from graph import build_graph
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field, StringConstraints
from telemetry import active_spans, send_trace
from tools import (
    DENIED,
    PERMISSIONS,
    WRITERS,
    DocumentAccessDenied,
    Tools,
    ToolUnavailable,
    request_authorization,
)

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]
ThreadId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,100}$")]
Chats = Counter("day28_agent_chats_total", "Chat and resume outcomes", ["outcome"])
Latency = Histogram("day28_agent_chat_seconds", "Chat and resume latency")


class Login(BaseModel):
    username: Text
    password: Annotated[str, Field(min_length=1, max_length=1024)]


class Chat(BaseModel):
    message: Text
    thread_id: ThreadId | None = None


class Resume(BaseModel):
    thread_id: ThreadId
    approve: Annotated[bool, Field(strict=True)]


class ToolCall(BaseModel):
    tool: Text
    args: dict = Field(default_factory=dict)


class ApprovalPrompt(BaseModel):
    action: Literal["create_credit_request"]
    account_id: str
    requested_vnd: int
    reason: str
    message: str


class ChatResult(BaseModel):
    thread_id: str
    status: Literal["done", "approval_required"]
    answer: str
    tool_calls: list[str]
    denied_tools: list[str]
    interrupt: ApprovalPrompt | None = None


class ThreadMessage(BaseModel):
    role: str
    content: str


class ThreadResult(BaseModel):
    thread_id: str
    messages: int
    checkpoint_id: str
    last: list[ThreadMessage]


class ToolResult(BaseModel):
    tool: str
    result: dict


@asynccontextmanager
async def lifespan(app):
    with ExitStack() as stack:
        local_demo = os.getenv("AGENT_LOCAL_DEMO") == "1"
        dsn = checkpoint_dsn()
        if dsn:
            saver = stack.enter_context(PostgresSaver.from_conn_string(dsn))
            saver.setup()
        elif local_demo:
            saver = InMemorySaver()
        else:
            raise RuntimeError("Cần AGENT_DB_PASSWORD hoặc AGENT_CHECKPOINT_DSN để lưu checkpoint")
        app.state.tools = Tools(local_demo=local_demo)
        app.state.graph = build_graph(saver, app.state.tools)
        app.state.locks = [Lock() for _ in range(64)]
        yield


app = FastAPI(lifespan=lifespan)
Identity = Annotated[dict, Depends(caller)]


def config(identity, thread_id):
    return {"configurable": {"thread_id": f"{identity['sub']}:{thread_id}"}}


def thread_lock(thread):
    return app.state.locks[hash(thread["configurable"]["thread_id"]) % len(app.state.locks)]


def pending_approval(state):
    return any(task.interrupts for task in state.tasks)


def invoke(payload, thread, thread_id, background):
    start = perf_counter()
    trace_start = time_ns()
    spans = []
    token = active_spans.set(spans)
    try:
        result = app.state.graph.invoke(payload, thread)
        pending = result.get("__interrupt__", ())
        status = "approval_required" if pending else "done"
        response = {
            "thread_id": thread_id, "status": status, "answer": result["answer"],
            "tool_calls": result["tool_calls"], "denied_tools": result["denied_tools"],
        }
        if pending:
            response["interrupt"] = pending[0].value
        Chats.labels(status).inc()
        background.add_task(send_trace, thread["configurable"]["thread_id"], trace_start, time_ns(), status, spans)
        return response
    except Exception:
        Chats.labels("error").inc()
        # BackgroundTasks không chạy khi request lỗi. Gửi ở luồng riêng để không giữ khóa thread,
        # không làm chậm câu trả lời lỗi và không tính vào độ trễ chat.
        Thread(target=send_trace, daemon=True, args=(
            thread["configurable"]["thread_id"], trace_start, time_ns(), "error", spans,
        )).start()
        raise
    finally:
        active_spans.reset(token)
        Latency.observe(perf_counter() - start)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/auth/login")
def login(body: Login):
    return {"access_token": authenticate(body.username, body.password), "token_type": "bearer", "role": body.username}


@app.post("/chat", response_model=ChatResult, response_model_exclude_none=True)
def chat(body: Chat, identity: Identity, request: Request, background: BackgroundTasks):
    thread_id = body.thread_id or uuid4().hex
    thread = config(identity, thread_id)
    with thread_lock(thread):
        if pending_approval(app.state.graph.get_state(thread)):
            raise HTTPException(409, "Thread đang chờ duyệt")
        token = request_authorization.set(request.headers["authorization"])
        try:
            return invoke({
                "messages": [("human", body.message)], "role": identity["role"],
                "thread_key": thread["configurable"]["thread_id"],
            }, thread, thread_id, background)
        finally:
            request_authorization.reset(token)


@app.post("/chat/resume", response_model=ChatResult, response_model_exclude_none=True)
def resume(body: Resume, identity: Identity, request: Request, background: BackgroundTasks):
    if identity["role"] not in WRITERS:
        raise HTTPException(403, "Vai trò không được duyệt")
    thread = config(identity, body.thread_id)
    with thread_lock(thread):
        state = app.state.graph.get_state(thread)
        if not state.values:
            raise HTTPException(404, "Không tìm thấy thread")
        if not pending_approval(state):
            raise HTTPException(409, "Thread không chờ duyệt")
        if body.approve and not app.state.tools.local_demo:
            # Sign the saved intent, never any replacement arguments from the client.
            try:
                with approved_request(
                    identity, request.headers["authorization"],
                    thread["configurable"]["thread_id"], state.values["intent"],
                ):
                    return invoke(Command(resume=True), thread, body.thread_id, background)
            except ApprovalConfigurationError as exc:
                raise HTTPException(503, "Chưa cấu hình khóa phê duyệt") from exc
        return invoke(Command(resume=body.approve), thread, body.thread_id, background)


@app.get("/threads/{thread_id}", response_model=ThreadResult)
def get_thread(thread_id: ThreadId, identity: Identity):
    state = app.state.graph.get_state(config(identity, thread_id))
    if not state.values:
        raise HTTPException(404, "Không tìm thấy thread")
    messages = state.values["messages"]
    return {
        "thread_id": thread_id, "messages": len(messages),
        "checkpoint_id": state.config["configurable"]["checkpoint_id"],
        "last": [{"role": message.type, "content": message.content} for message in messages[-10:]],
    }


@app.post("/tools/call", response_model=ToolResult)
def call_tool(body: ToolCall, identity: Identity, request: Request):
    roles = PERMISSIONS.get(body.tool)
    if roles is None:
        raise HTTPException(404, "Không tìm thấy công cụ")
    if identity["role"] not in roles or body.tool == "create_credit_request":
        DENIED.labels(body.tool, identity["role"]).inc()
        raise HTTPException(403, "Vai trò hoặc đường gọi không được phép dùng công cụ này")
    token = request_authorization.set(request.headers["authorization"])
    try:
        return {"tool": body.tool, "result": app.state.tools.call(body.tool, body.args)}
    except DocumentAccessDenied as exc:
        DENIED.labels(body.tool, identity["role"]).inc()
        raise HTTPException(403, str(exc)) from exc
    except ToolUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    finally:
        request_authorization.reset(token)


@app.get("/sandbox/probe")
def sandbox_probe(identity: Identity):
    try:
        return app.state.tools.sandbox("/probe")
    except ToolUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})
