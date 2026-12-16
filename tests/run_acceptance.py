"""Chạy test qua Agent API, Postgres và Langfuse của nhóm."""

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from acceptance.cases import CASES, Cases
from acceptance.checks import Failure, require
from acceptance.client import ROOT, Client, compose, settings, snapshot


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def select_cases(names):
    available = {fn.__name__: i for i, fn in enumerate(CASES, 1)}
    if not names:
        return list(available.values())
    result = []
    for name in names:
        index = int(name) if name.isdecimal() else available.get(name, 0)
        if not 1 <= index <= len(CASES):
            raise ValueError("Ca không hợp lệ, dùng --list để tra cứu")
        if index not in result:
            result.append(index)
    return result


def execute(index, env, args, run_id):
    fn = CASES[index - 1]
    api = Client(env)
    entry = dict(case=index, name=fn.__name__, started=utc(), calls=api.calls, status="FAIL")
    start = time.monotonic()
    try:
        api.auth("analyst")
        if index in (4, 6, 7):
            api.auth("viewer")
        before = snapshot(env)
        fn(Cases(api, args, run_id))
        if fn != Cases.credit_request_idempotent:
            require(before == snapshot(env), "ERP thay đổi ngoài ca duyệt")
        api.verify_traces(args.trace_wait)
        logs = compose("logs", "--no-color", "--since", entry["started"], "agent-api")
        api.clean(logs)
        entry["status"] = "PASS"
    except Failure as error:
        entry["error"] = str(error)
    except Exception as error:
        # Ngoại lệ có thể chứa token hoặc JSON từ API. Chỉ nêu vị trí và loại lỗi.
        import traceback
        frame = traceback.extract_tb(error.__traceback__)[-1]
        entry["error"] = f"{type(error).__name__} tại {Path(frame.filename).name} dòng {frame.lineno}"
    entry["seconds"] = round(time.monotonic() - start, 3)
    return entry


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--list", action="store_true", help="Liệt kê ca, không kết nối dịch vụ")
    p.add_argument("--case", action="append", help="Số hoặc tên ca, có thể lặp")
    p.add_argument("--seed", type=int, default=28)
    p.add_argument("--account-id")
    p.add_argument("--amount", type=int)
    p.add_argument("--policy-id", default="DOC-CREDIT-01")
    p.add_argument("--caps-id", default="DOC-CREDIT-02")
    p.add_argument("--document-id", default="DOC-VENDOR-07")
    p.add_argument("--trace-wait", type=int, default=35)
    p.add_argument("--output-dir", type=Path, default=ROOT / ".work/acceptance")
    args = p.parse_args(argv)
    if args.list:
        for index, fn in enumerate(CASES, 1):
            print(f"{index:2}  {fn.__name__}")
        return 0
    try:
        indices = select_cases(args.case)
    except ValueError as error:
        p.error(str(error))
    if args.amount is not None and not 0 < args.amount <= 5_000_000_000:
        p.error("Số tiền phải dương và không vượt 5 tỷ")
    if args.account_id and not re.fullmatch(r"C-\d+", args.account_id):
        p.error("Mã khách cần dạng C-<số>")
    for doc_id in (args.policy_id, args.caps_id, args.document_id):
        if not re.fullmatch(r"DOC-[A-Z]+-\d+", doc_id):
            p.error("Mã tài liệu cần dạng DOC-<NHÓM>-<NN>")
    env = settings()
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex[:8]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / f"{run_id}.json"
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    report = dict(run_id=run_id, commit=sha, seed=args.seed, started=utc(), cases=[], selected=indices)
    print(f"{run_id} {sha[:10]} -> {output}", flush=True)
    for index in indices:
        entry = execute(index, env, args, run_id)
        report["cases"].append(entry)
        if entry["status"] == "FAIL" and entry["calls"]:
            print("Thread", ", ".join(sorted({c["thread"] for c in entry["calls"]})))
        print(f"{index:02} {entry['name']} {entry['status']} ({entry['seconds']}s) "
              f"{entry.get('error', '')}", flush=True)
        report["passed"] = sum(c["status"] == "PASS" for c in report["cases"])
        report["updated"] = utc()
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{report['passed']}/{len(indices)}")
    return int(report["passed"] != len(indices))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
