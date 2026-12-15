#!/usr/bin/env python3
"""Chờ Gold công bố lần đầu và Qdrant có tài liệu, để `make up && make test` không chạy khi chưa có dữ liệu."""
import sys
import time

from run_checks import env, http, pipeline

TIMEOUT = 600


def main():
    started = time.monotonic()
    ready = {"Gold": lambda: pipeline("GET", "/publication")[0] == 200,
             "tài liệu Qdrant": lambda: http("GET", "http://127.0.0.1:28107/collections/docs", None,
                                             {"api-key": env("QDRANT_API_KEY")})[0] == 200}
    while ready and time.monotonic() - started < TIMEOUT:
        for name in list(ready):
            try:
                if ready[name]():
                    print(f"{name}: sẵn sàng sau {time.monotonic() - started:.0f} giây", flush=True)
                    del ready[name]
            except OSError:
                pass  # dịch vụ đang khởi động lại
        if ready:
            time.sleep(3)
    if ready:
        print("Quá hạn, chưa có:", ", ".join(ready), "· xem DAG ở http://127.0.0.1:28102")
    return 1 if ready else 0


if __name__ == "__main__":
    sys.exit(main())
