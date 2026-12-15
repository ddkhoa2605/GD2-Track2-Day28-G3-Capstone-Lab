#!/usr/bin/env python3
"""Chờ mọi container của project sẵn sàng (thay cho `docker compose up --wait`, vốn treo khi có
service chạy một lần thoát mã 0, ví dụ register-cdc).

Quy tắc: service có healthcheck -> phải `healthy`; service chạy một lần -> `exited` mã 0;
service không có healthcheck -> `running`; qdrant (image không có curl) -> kiểm bằng HTTP từ ngoài.
Thoát 0 khi tất cả sẵn sàng, 1 khi quá hạn hoặc có container hỏng.
"""
import json, os, subprocess, sys, time, urllib.request

sys.stdout.reconfigure(encoding="utf-8")  # console Windows mặc định cp1252

TIMEOUT = int(os.environ.get("WAIT_TIMEOUT", "900"))
ONE_SHOT = {"register-cdc"}


def env_value(name):
    if os.environ.get(name):
        return os.environ[name]
    try:
        for line in open(".env", encoding="utf-8"):
            if line.startswith(name + "="):
                return line.strip().split("=", 1)[1]
    except FileNotFoundError:
        pass
    return ""


def containers():
    out = subprocess.run(["docker", "compose", "ps", "-a", "--format", "json"],
                         capture_output=True, text=True, check=True).stdout
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if line:
            data = json.loads(line)
            rows.extend(data if isinstance(data, list) else [data])
    return rows


def qdrant_ok():
    req = urllib.request.Request("http://127.0.0.1:28107/collections",
                                 headers={"api-key": env_value("QDRANT_API_KEY")})
    try:
        return urllib.request.urlopen(req, timeout=3).status == 200
    except Exception:
        return False


def state(c):
    name, st, health = c["Service"], c["State"], c.get("Health", "")
    if name in ONE_SHOT or (st == "exited" and not health):
        return ("ok", "") if st == "exited" and c.get("ExitCode", 1) == 0 else \
               ("fail", f"{name} thoát mã {c.get('ExitCode')}") if st == "exited" else ("wait", name)
    if st in ("dead", "exited"):
        return "fail", f"{name} {st} (mã {c.get('ExitCode')})"
    if name == "qdrant":
        return ("ok", "") if st == "running" and qdrant_ok() else ("wait", name)
    if health:
        return ("ok", "") if health == "healthy" else \
               ("fail", f"{name} unhealthy") if health == "unhealthy" else ("wait", name)
    return ("ok", "") if st == "running" else ("wait", name)


def main():
    deadline = time.time() + TIMEOUT
    while True:
        rows = containers()
        results = [state(c) for c in rows]
        failed = [m for s, m in results if s == "fail"]
        waiting = [m for s, m in results if s == "wait"]
        if failed:
            print("LỖI:", "; ".join(failed)); return 1
        if rows and not waiting:
            print(f"Sẵn sàng: {len(rows)} container."); return 0
        if time.time() > deadline:
            print("Quá hạn, còn chờ:", ", ".join(waiting) or "(chưa có container)"); return 1
        print("Đang chờ:", ", ".join(waiting) or "(chưa có container)", flush=True)
        time.sleep(5)


if __name__ == "__main__":
    sys.exit(main())
