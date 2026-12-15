"""Verify CP1 dependencies from the Agent environment without printing credentials."""

import argparse
import json
import os
from uuid import uuid4

import httpx
import psycopg
from langgraph.checkpoint.postgres import PostgresSaver

from config import checkpoint_dsn
from graph import build_graph
from tools import Tools


class CheckError(Exception):
    pass


def check_postgres():
    dsn = checkpoint_dsn()
    if not dsn:
        raise CheckError("Thiếu AGENT_DB_PASSWORD hoặc AGENT_CHECKPOINT_DSN")
    config = {"configurable": {"thread_id": f"cp1-smoke:{uuid4().hex}"}}
    with psycopg.connect(dsn, connect_timeout=5) as connection:
        database, role = connection.execute("SELECT current_database(), current_user").fetchone()
    if (database, role) != ("agent", "agent_state"):
        raise CheckError("Cần kết nối DB agent bằng role agent_state")

    with PostgresSaver.from_conn_string(dsn) as saver:
        saver.setup()
        try:
            graph = build_graph(saver, Tools(local_demo=True))
            graph.invoke({
                "messages": [("human", "C-2001")], "role": "analyst",
                "thread_key": config["configurable"]["thread_id"],
            }, config)
            with PostgresSaver.from_conn_string(dsn) as reopened:
                graph = build_graph(reopened, Tools(local_demo=True))
                state = graph.get_state(config)
                if state.values.get("account_id") != "C-2001" or len(state.values.get("messages", [])) != 2:
                    raise CheckError("Không đọc lại được checkpoint")
        finally:
            saver.delete_thread(config["configurable"]["thread_id"])


def check_litellm():
    url = os.getenv("AGENT_LITELLM_URL", "http://litellm:4000").rstrip("/")
    key = os.getenv("AGENT_LITELLM_KEY")
    if not key:
        raise CheckError("Thiếu AGENT_LITELLM_KEY")
    tool = {
        "type": "function",
        "function": {
            "name": "cp1_echo",
            "description": "Kiểm tra cấu trúc lời gọi công cụ",
            "parameters": {
                "type": "object", "properties": {"value": {"type": "string"}},
                "required": ["value"],
            },
        },
    }
    with httpx.Client(timeout=45, trust_env=False) as client:
        response = client.get(f"{url}/health/liveliness")
        if response.status_code != 200:
            raise CheckError(f"Health LiteLLM trả HTTP {response.status_code}")
        path = f"{url}/v1/chat/completions"
        body = {
            "model": "llm",
            "messages": [{"role": "user", "content": "Gọi cp1_echo với value là cp1."}],
            "tools": [tool],
            "tool_choice": {"type": "function", "function": {"name": "cp1_echo"}},
        }
        bad_key = client.post(path, headers={"Authorization": "Bearer cp1-invalid-key"}, json=body)
        if bad_key.status_code != 401:
            raise CheckError(f"Khóa sai trả HTTP {bad_key.status_code}, mong đợi 401")
        good_key = client.post(path, headers={"Authorization": f"Bearer {key}"}, json=body)
        if good_key.status_code != 200:
            raise CheckError(f"Tool calling với alias llm trả HTTP {good_key.status_code}")
        try:
            calls = good_key.json()["choices"][0]["message"]["tool_calls"]
            matched = any(
                call["function"]["name"] == "cp1_echo"
                and json.loads(call["function"]["arguments"]).get("value") == "cp1"
                for call in calls
            )
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            matched = False
        if not matched:
            raise CheckError("Thiếu tool call cp1_echo với tham số hợp lệ")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("postgres", "litellm", "all"), nargs="?", default="all")
    target = parser.parse_args().target
    failed = False
    for name, check in (("postgres", check_postgres), ("litellm", check_litellm)):
        if target not in (name, "all"):
            continue
        try:
            check()
        except CheckError as exc:
            print(f"FAIL {name}: {exc}")
            failed = True
        except (httpx.HTTPError, psycopg.Error, ValueError) as exc:
            print(f"FAIL {name}: {type(exc).__name__}. Kiểm tra cấu hình, mạng hoặc quyền.")
            failed = True
        else:
            print(f"PASS {name}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
