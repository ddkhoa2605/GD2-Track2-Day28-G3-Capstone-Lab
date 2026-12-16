"""Đọc trực tiếp API Prometheus, Grafana và Langfuse. Không dừng dịch vụ."""

import argparse
import base64
import math
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

from acceptance.client import LANGFUSE, ROOT, http, settings
from acceptance.checks import Failure, require
from run_acceptance import utc

PROM = "http://127.0.0.1:28106/api/v1"
GRAFANA = "http://127.0.0.1:28105/api"
JOBS = {"agent-api", "litellm", "mcp-data", "mcp-knowledge", "mcp-actions", "pipeline",
        "research-agent", "sandbox-runner", "qdrant", "prometheus"}
RULES = {"day28:chats_1h", "day28:availability_1h", "day28:latency_p95_5m",
         "PipelineStalled", "PipelineErrors", "ScrapeDown", "AgentAvailabilityLow", "AgentLatencyHigh"}


def basic(user, secret):
    require(user and secret, "Thiếu thông tin xác thực dashboard hoặc trace")
    return "Basic " + base64.b64encode(f"{user}:{secret}".encode()).decode()


def prom(path):
    result = http(PROM, path, timeout=10)
    require(result["status"] == "success", "Prometheus không trả dữ liệu")
    return result["data"]


def active(expr, end):
    query = urlencode(dict(query=expr, start=end - 3600, end=end, step=30))
    series = prom("/query_range?" + query)["result"]
    return any(math.isfinite(float(v)) for row in series for _, v in row["values"])


def metrics(env):
    targets = prom("/targets?state=active")["activeTargets"]
    up = {t["labels"]["job"] for t in targets if t["health"] == "up"}
    print(f"UP {len(up & JOBS)}/{len(JOBS)}. Thiếu hoặc DOWN: {', '.join(sorted(JOBS - up)) or '-'}")
    rules = {rule["name"]: rule for group in prom("/rules")["groups"] for rule in group["rules"]}
    good = {name for name in RULES if name in rules and rules[name]["health"] == "ok"}
    print(f"Rule hoạt động {len(good)}/{len(RULES)}")
    for alert in prom("/alerts")["alerts"]:
        print(alert["labels"]["alertname"], alert["labels"].get("job", ""), alert["state"])

    auth = basic("admin", env.get("GRAFANA_ADMIN_PASSWORD"))
    source = http(GRAFANA, "/datasources/uid/day28-prom/health", auth=auth, timeout=10)
    require(source.get("status") == "OK", "Grafana không truy cập được Prometheus")
    board = http(GRAFANA, "/dashboards/uid/day28-g3", auth=auth, timeout=10)["dashboard"]
    end = int(time.time())
    panels = board["panels"]
    populated = 0
    for panel in panels:
        if any(active(target["expr"], end) for target in panel["targets"]):
            populated += 1
        else:
            print(f"Chưa có dữ liệu: {panel['title']}")
    print(f"Panel có dữ liệu trong giờ qua {populated}/{len(panels)}")
    return len(targets) == len(JOBS) and up == JOBS and good == RULES and populated >= 12


def traces(env):
    auth = basic(env.get("LANGFUSE_PUBLIC_KEY"), env.get("LANGFUSE_SECRET_KEY"))
    for name in ("agent-chat", "litellm-acompletion"):
        query = urlencode(dict(name=name, limit=20))
        results = http(LANGFUSE, "/traces?" + query, auth=auth, timeout=10)["data"]
        require(any(t.get("name") == name for t in results), f"Thiếu trace {name}")
        print(f"Đã tìm thấy trace {name}")
    print("Đối chiếu đúng session và span tool bằng tests/run_acceptance.py.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--metrics-only", action="store_true", help="Chẩn đoán riêng Prometheus và Grafana")
    args = parser.parse_args()
    print(utc())
    env = settings(args.env_file)
    try:
        ready = metrics(env)
        if not args.metrics_only:
            traces(env)
        else:
            print("Chỉ kiểm tra metrics, chưa xác nhận trace.")
        return int(not ready)
    except Failure as error:
        print(error)
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
