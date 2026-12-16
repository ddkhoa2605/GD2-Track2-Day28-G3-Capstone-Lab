import re
from typing import Annotated, TypedDict

from approval import CreditIntent, credit_arguments
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import interrupt
from model_chat import read_chat
from pydantic import ValidationError
from telemetry import tool_span
from tools import DENIED, PERMISSIONS, ToolUnavailable


class ChatState(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    account_id: str
    role: str
    thread_key: str
    intent: dict | None
    approved: bool
    answer: str
    tool_calls: list[str]
    denied_tools: list[str]


def local_decision(message, previous_account):
    """Parse an explicit credit command. Other patterns are demo-only."""
    account = re.search(r"\bC-[0-9]+\b", message)
    account_id = account[0] if account else previous_account
    lowered = message.casefold()
    if lowered.startswith("tạo yêu cầu"):
        match = re.fullmatch(
            r"Tạo yêu cầu nâng hạn mức ([0-9]{1,10}) VND cho (C-[0-9]+), lý do (.+)",
            message, re.IGNORECASE,
        )
        args = {"requested_vnd": int(match[1]), "account_id": match[2], "reason": match[3]} if match else {}
        return "create_credit_request", args, account_id
    if lowered.startswith("chạy python:"):
        return "run_python", {"code": message.partition(":")[2].strip()}, account_id
    if "đơn hàng" in lowered:
        return "read_erp", {"account_id": account_id}, account_id
    if account_id:
        return "read_crm", {"account_id": account_id}, account_id
    return None, {}, account_id


def build_graph(checkpointer, tools):
    def finish(answer):
        return {"answer": answer, "messages": [("assistant", answer)]}

    def turn(state):
        result = {"intent": None, "approved": False, "answer": "", "tool_calls": [], "denied_tools": []}
        name, args, account = local_decision(state["messages"][-1].content, state.get("account_id"))
        if not tools.local_demo and name not in {"create_credit_request", "run_python"}:
            answer, called, denied = read_chat(state, tools)
            return result | {"tool_calls": called, "denied_tools": denied} | finish(answer)
        if account:
            result["account_id"] = account
        if not name:
            return result | finish("Hãy cung cấp mã khách C-<số> để tra cứu.")
        if state["role"] not in PERMISSIONS[name]:
            with tool_span(name, "denied"):
                DENIED.labels(name, state["role"]).inc()
            return result | {"denied_tools": [name]} | finish(f"Từ chối công cụ {name} theo quyền truy cập.")
        result["tool_calls"] = [name]
        if name == "create_credit_request":
            try:
                return result | {"intent": CreditIntent.model_validate(args).model_dump()}
            except ValidationError:
                return result | finish("Yêu cầu cần mã khách, số tiền VND hợp lệ và lý do.")
        try:
            data = tools.call(name, args)
        except ToolUnavailable as exc:
            return result | finish(str(exc))
        if name == "read_crm":
            answer = f"{data['account_id']} · {data['name']} · {data['region']} · hạn mức {data['credit_vnd']:,} VND."
        elif name == "read_erp":
            answer = f"Đơn hàng: {', '.join(order['order_id'] for order in data['orders'])}."
        else:
            answer = (
                f"Python ({data['runtime']}), mã thoát {data['exit_code']}. "
                f"Quá hạn: {data['timed_out']}.\n{data['stdout']}\n{data['stderr']}"
            ).strip()
        return result | finish(answer)

    def approval(state):
        intent = state["intent"]
        with tool_span("credit_request_approval"):
            approved = interrupt({
                "action": "create_credit_request", **intent,
                "message": "Bạn có duyệt yêu cầu nâng hạn mức này không?",
            })
        return {"approved": approved} if approved else finish("Người duyệt đã từ chối.")

    def write_request(state):
        intent = CreditIntent.model_validate(state["intent"])
        try:
            result = tools.call("create_credit_request", credit_arguments(state["thread_key"], intent))
        except ToolUnavailable as exc:
            return finish(str(exc))
        return finish(f"Yêu cầu {result['request_id']} · {result['status']}.")

    graph = StateGraph(ChatState)
    graph.add_node("turn", turn)
    graph.add_node("approval", approval)
    graph.add_node("write_request", write_request)
    graph.add_edge(START, "turn")
    graph.add_conditional_edges("turn", lambda state: "approval" if state["intent"] else END)
    graph.add_conditional_edges("approval", lambda state: "write_request" if state["approved"] else END)
    graph.add_edge("write_request", END)
    return graph.compile(checkpointer=checkpointer)
