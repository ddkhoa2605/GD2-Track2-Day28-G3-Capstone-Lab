"""Send Agent timing and tool names to the lab's Langfuse OTLP endpoint."""

import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar
from secrets import token_hex
from time import time_ns

import httpx
from langgraph.errors import GraphInterrupt

logger = logging.getLogger(__name__)
active_spans = ContextVar("agent_trace_spans", default=None)


@contextmanager
def tool_span(name, outcome="ok", kind="tool"):
    spans = active_spans.get()
    if spans is None:
        yield
        return
    start = time_ns()
    try:
        yield
    except GraphInterrupt:
        outcome = "approval_required"
        raise
    except Exception:
        outcome = "error"
        raise
    finally:
        spans.append((name, start, time_ns(), outcome, kind))


def attributes(values):
    return [{"key": key, "value": {"stringValue": value}} for key, value in values.items()]


def send_trace(session, start, end, outcome, tools):
    public = os.getenv("LANGFUSE_PUBLIC_KEY")
    secret = os.getenv("LANGFUSE_SECRET_KEY")
    if not public or not secret:
        return
    url = os.getenv("LANGFUSE_HOST", "http://langfuse-web:3000").rstrip("/")
    trace_id, root_id = token_hex(16), token_hex(8)
    common = {"langfuse.trace.name": "agent-chat", "langfuse.session.id": session}
    root = {
        "traceId": trace_id, "spanId": root_id, "name": "agent-chat",
        "startTimeUnixNano": str(start), "endTimeUnixNano": str(end),
        "attributes": attributes(common | {"langfuse.observation.type": "agent", "agent.outcome": outcome}),
    }
    spans = [root]
    for name, tool_start, tool_end, tool_outcome, kind in tools:
        spans.append({
            "traceId": trace_id, "spanId": token_hex(8), "parentSpanId": root_id, "name": name,
            "startTimeUnixNano": str(tool_start), "endTimeUnixNano": str(tool_end),
            "attributes": attributes(common | {"langfuse.observation.type": kind, "agent.outcome": tool_outcome}),
        })
    payload = {"resourceSpans": [{
        "resource": {"attributes": attributes({"service.name": "agent-api"})},
        "scopeSpans": [{"scope": {"name": "agent-api"}, "spans": spans}],
    }]}
    try:
        response = httpx.post(f"{url}/api/public/otel/v1/traces", auth=(public, secret), json=payload, timeout=3)
        response.raise_for_status()
        if response.content and response.json().get("partialSuccess", {}).get("rejectedSpans"):
            logger.warning("Langfuse rejected OTLP spans")
    except httpx.HTTPStatusError as exc:
        logger.warning("Langfuse OTLP export failed (HTTP %s)", exc.response.status_code)
    except Exception as exc:  # noqa: BLE001 - mất trace được, nhưng không được che lỗi gốc của lượt chat
        logger.warning("Langfuse OTLP export failed (%s)", type(exc).__name__)
