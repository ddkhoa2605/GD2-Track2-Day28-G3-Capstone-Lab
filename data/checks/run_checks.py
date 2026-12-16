#!/usr/bin/env python3
"""Nghiệm thu CP2 và CP3 trên hệ đang chạy: đổi nguồn bằng SQL rồi chờ DAG thật xử lý.

python data/checks/run_checks.py cp2 | tee evidence/cp2-cdc.txt
python data/checks/run_checks.py cp3 | tee evidence/cp3-lakehouse.txt

Script chọn khách từ dữ liệu hiện có và trả lại giá trị cũ khi xong. Chỉ chạy trên máy lab.
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
CAP = 400_000_000  # trần SME
failures = 0


def env(name):
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip()
    return os.environ.get(name, "")


def check(name, ok, detail=""):
    global failures
    failures += not ok
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" · {detail}" if detail != "" else ""), flush=True)


def note(text):
    print(f"{datetime.now(timezone.utc):%H:%M:%SZ} {text}", flush=True)


def compose(*args, stdin=None):
    done = subprocess.run(["docker", "compose", *args], cwd=ROOT, input=stdin, capture_output=True,
                          text=True, encoding="utf-8", timeout=180)
    if done.returncode:
        raise RuntimeError(f"docker compose {args[:4]}: {done.stderr.strip()[-500:]}")
    return done.stdout.strip()


def sql(text, db="capstone"):
    # Câu SQL đi qua stdin để tiếng Việt không hỏng trên Windows
    return compose("exec", "-T", "postgres", "psql", "-U", "postgres", "-d", db, "-XqAt",
                   "-v", "ON_ERROR_STOP=1", stdin=text)


def http(method, url, body=None, headers=None):
    request = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        raw = error.read()
        return error.code, json.loads(raw) if raw.startswith(b"{") else raw.decode("utf-8", "replace")


def pipeline(method, path, body=None):
    return http(method, "http://127.0.0.1:28116" + path, body,
                {"Authorization": f"Bearer {env('PIPELINE_TOKEN')}"})


def wait(description, probe, timeout=240):
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        value = probe()
        if value:
            check(description, True, f"{time.monotonic() - started:.0f} giây")
            return value
        time.sleep(2)
    check(description, False, f"quá {timeout} giây")
    return None


def topic_rows(topic):
    raw = compose("exec", "-T", "kafka", "/opt/kafka/bin/kafka-get-offsets.sh",
                  "--bootstrap-server", "localhost:9092", "--topic", topic)
    return int(raw.rsplit(":", 1)[1])


def last_event(topic, offset):
    raw = compose("exec", "-T", "kafka", "/opt/kafka/bin/kafka-console-consumer.sh", "--bootstrap-server",
                  "localhost:9092", "--topic", topic, "--partition", "0", "--offset", str(offset),
                  "--max-messages", "1", "--timeout-ms", "15000")
    return json.loads(raw.splitlines()[0])


def cp2():
    print("== Dữ liệu xác định")
    runs = [subprocess.run([sys.executable, str(ROOT / "data/generator/generate.py"), "--seed", "28"],
                           capture_output=True, text=True, check=True).stdout for _ in range(2)]
    print(runs[0].strip())
    check("hai lần sinh cùng seed cho cùng SHA-256", runs[0] == runs[1])
    before = sql("SELECT count(*) FROM erp.orders")
    print(compose("run", "--rm", "data-init").splitlines()[-1])
    check("nạp lại không nhân đôi dữ liệu", sql("SELECT count(*) FROM erp.orders") == before, f"{before} đơn")

    print("== Debezium")
    status = http("GET", "http://127.0.0.1:28115/connectors/vin-day28/status")[1]
    states = [status["connector"]["state"], *(task["state"] for task in status["tasks"])]
    check("connector và task RUNNING", states == ["RUNNING", "RUNNING"], states)
    config = http("GET", "http://127.0.0.1:28115/connectors/vin-day28/config")[1]
    check("REST API không lộ mật khẩu cdc", config["database.password"] == "${env:CDC_PASSWORD}")
    for table, minimum in (("crm.accounts", 200), ("erp.orders", 2000), ("erp.credit_requests", 300)):
        rows, events = int(sql(f"SELECT count(*) FROM {table}")), topic_rows(f"vin.{table}")
        check(f"vin.{table} đủ snapshot", rows >= minimum and events >= rows, f"SQL {rows} dòng, topic {events} sự kiện")

    print("== Bắt thay đổi")
    account, credit = sql("SELECT id, credit_vnd FROM crm.accounts WHERE status='active' ORDER BY id LIMIT 1").split("|")
    topic, offset = "vin.crm.accounts", topic_rows("vin.crm.accounts")
    sql(f"UPDATE crm.accounts SET credit_vnd = credit_vnd - 1000000 WHERE id = '{account}'")
    try:
        if wait("UPDATE xuất hiện trong topic", lambda: topic_rows(topic) > offset, 30):
            event = last_event(topic, offset)
            print(json.dumps({k: event[k] for k in ("op", "before", "after")}, ensure_ascii=False))
            check("sự kiện có đúng giá trị trước và sau", event["op"] == "u"
                  and event["before"]["credit_vnd"] == int(credit)
                  and event["after"]["credit_vnd"] == int(credit) - 1_000_000, account)
    finally:
        sql(f"UPDATE crm.accounts SET credit_vnd = {credit} WHERE id = '{account}'")


def version():
    return pipeline("GET", "/publication")[1]["gold_version"]


def facts(account):
    return pipeline("GET", f"/facts/{account}")


def settle():
    """Chờ Gold công bố mọi sự kiện đang có trong Kafka."""
    def done():
        offsets = pipeline("GET", "/publication")[1].get("offsets", {})
        return all(offsets.get(t) == topic_rows(t) - 1
                   for t in ("vin.crm.accounts", "vin.erp.orders", "vin.erp.credit_requests"))
    wait("Gold bắt kịp Kafka", done)


def cp3():
    wait("Gold đã công bố lần đầu", lambda: pipeline("GET", "/publication")[0] == 200, 300)
    settle()
    print("== Trạng thái ban đầu")
    print(json.dumps(pipeline("GET", "/publication")[1], ensure_ascii=False))
    print(json.dumps(pipeline("GET", "/tables")[1], ensure_ascii=False))

    def source_matches_serving():
        return sql("""
        WITH expected AS (
          SELECT a.id, a.display_name, a.region, a.segment, a.status, a.credit_vnd,
            (SELECT count(*) FROM erp.orders o WHERE o.account_id = a.id AND o.status = 'confirmed') n,
            (SELECT coalesce(sum(amount_vnd), 0) FROM erp.orders o WHERE o.account_id = a.id AND o.status = 'confirmed') total,
            (SELECT count(*) FROM erp.credit_requests r WHERE r.account_id = a.id AND r.status = 'submitted') open
          FROM crm.accounts a),
        published AS (SELECT account_id, display_name, region, segment, status, credit_vnd, confirmed_orders,
            confirmed_total_vnd, open_credit_requests FROM serving.account_features)
        SELECT count(*) FROM ((TABLE expected EXCEPT TABLE published) UNION ALL (TABLE published EXCEPT TABLE expected)) d""")
    difference = source_matches_serving()
    check("serving khớp SQL tính trực tiếp trên nguồn", difference == "0", f"{difference} dòng lệch")

    print("== 1. Sửa nguồn")
    account = sql("SELECT account_id FROM erp.orders GROUP BY account_id HAVING count(*) FILTER "
                  "(WHERE status='confirmed') > 0 ORDER BY account_id LIMIT 1")
    order, amount = sql(f"SELECT id, amount_vnd FROM erp.orders WHERE account_id='{account}' "
                        "AND status='confirmed' ORDER BY id LIMIT 1").split("|")
    start, total = version(), facts(account)[1]["confirmed_total_vnd"]
    note(f"{account}: tăng đơn {order} thêm 3.000.000, gold_version {start}, confirmed_total_vnd {total}")
    sql(f"UPDATE erp.orders SET amount_vnd = amount_vnd + 3000000 WHERE id = '{order}'")
    wait("gold_version tăng", lambda: version() > start, 120)
    current = facts(account)[1]
    check("confirmed_total_vnd tăng đúng 3.000.000", current["confirmed_total_vnd"] == total + 3_000_000,
          f"{current['confirmed_total_vnd']} ở version {current['gold_version']}")
    sql(f"UPDATE erp.orders SET amount_vnd = {amount} WHERE id = '{order}'")
    settle()

    print("== 2. Vượt trần phân khúc")
    sme, credit = sql("SELECT id, credit_vnd FROM crm.accounts WHERE segment='sme' ORDER BY id LIMIT 1").split("|")
    start, before = version(), facts(sme)
    since = sql("SELECT now()", "airflow")
    note(f"{sme}: hạn mức {credit} -> {CAP + 1_000_000}")
    sql(f"UPDATE crm.accounts SET credit_vnd = {CAP + 1_000_000} WHERE id = '{sme}'")

    def blocked():
        return sql(f"SELECT run_id FROM task_instance WHERE dag_id='cdc_pipeline' AND task_id='contract_check' "
                   f"AND state='failed' AND start_date > '{since}' ORDER BY start_date LIMIT 1", "airflow")
    run_id = wait("contract_check đỏ", blocked, 150)
    if run_id:
        time.sleep(5)
        tasks = sql("SELECT task_id, state, try_number FROM task_instance WHERE dag_id='cdc_pipeline' "
                    f"AND run_id='{run_id}' ORDER BY task_id", "airflow")
        print(tasks)
        check("contract_check không retry", "contract_check|failed|1" in tasks)
        check("silver_to_gold upstream_failed", "silver_to_gold|upstream_failed" in tasks)
    check("Gold giữ nguyên", version() == start and facts(sme) == before, f"version {version()}")
    fail = next((e for e in pipeline("GET", "/lineage/events?limit=20")[1]["events"] if e["eventType"] == "FAIL"), None)
    check("lineage có FAIL của bước contract", bool(fail) and fail["job"]["name"] == "pipeline.contract")
    status, detail = pipeline("POST", "/steps/contract", {"airflow_run_id": "checks"})
    check("bước contract trả 422 kèm quarantine", status == 422 and detail["quarantine"].startswith("quarantine/"),
          json.dumps(detail, ensure_ascii=False))
    since = sql("SELECT now()", "airflow")
    note(f"{sme}: sửa lại {int(credit) - 2_000_000}")
    sql(f"UPDATE crm.accounts SET credit_vnd = {int(credit) - 2_000_000} WHERE id = '{sme}'")
    wait("Gold công bố lại sau khi sửa nguồn", lambda: version() > start, 120)
    check("giá trị mới đã vào Gold", facts(sme)[1]["credit_vnd"] == int(credit) - 2_000_000)
    sql(f"UPDATE crm.accounts SET credit_vnd = {credit} WHERE id = '{sme}'")
    settle()

    print("== 3. Thêm rồi xóa khách")
    new = "C-" + str(int(sql("SELECT max(substr(id, 3)::bigint) FROM crm.accounts")) + 1)
    sql(f"INSERT INTO crm.accounts VALUES ('{new}', 'Công ty TNHH Thử Xóa', 'Tây Nguyên', 'sme', 'pending', 50000000)")
    wait(f"{new} xuất hiện trong Gold", lambda: facts(new)[0] == 200, 120)
    sql(f"DELETE FROM crm.accounts WHERE id = '{new}'")
    wait(f"{new} biến mất khỏi Gold", lambda: facts(new)[0] == 404, 120)
    check("serving cũng đã xóa", sql(f"SELECT count(*) FROM serving.account_features WHERE account_id='{new}'") == "0")
    settle()

    print("== 4. Replay")
    start, rows = version(), pipeline("GET", "/tables")[1]["tables"]["bronze/cdc"]["rows"]
    changed = [pipeline("POST", "/steps/bronze", {"airflow_run_id": "checks"})[1]["changed"] for _ in range(2)]
    for step in ("silver", "contract", "gold", "publish"):
        status, _ = pipeline("POST", f"/steps/{step}", {"airflow_run_id": "checks"})
        check(f"chạy lại {step}", status == 200, status)
    tables = pipeline("GET", "/tables")[1]["tables"]
    check("bronze hai lần không thêm dòng", changed == [False, False] and tables["bronze/cdc"]["rows"] == rows, f"{rows} dòng")
    check("Gold không đổi version", version() == start == tables["gold/account_facts"]["version"], f"version {start}")
    difference = source_matches_serving()
    check("sau mọi thay đổi serving vẫn khớp nguồn", difference == "0", f"{difference} dòng lệch")

    print("== 5. Tài liệu và tìm kiếm")
    qdrant = {"api-key": env("QDRANT_API_KEY")}

    def points():
        status, body = http("POST", "http://127.0.0.1:28107/collections/docs/points/count", {"exact": True}, qdrant)
        return body["result"]["count"] if status == 200 else 0
    if not points():
        for step in ("docs_bronze", "docs_silver", "docs_contract", "docs_embed"):
            print(step, *pipeline("POST", f"/steps/{step}", {"airflow_run_id": "checks"}))
    documents = json.loads((ROOT / "data/generator/documents.json").read_text(encoding="utf-8"))
    check("Qdrant đủ tài liệu", points() == len(documents), f"{points()} điểm")
    question = "Ai được phê duyệt hạn mức tín dụng?"
    vector = http("POST", "http://127.0.0.1:28108/v1/embeddings", {"model": "embed", "input": question},
                  {"Authorization": f"Bearer {env('LITELLM_MASTER_KEY')}"})[1]["data"][0]["embedding"]

    def search(roles):
        hits = http("POST", "http://127.0.0.1:28107/collections/docs/points/query", {
            "query": vector, "limit": len(documents), "with_payload": True,
            "filter": {"must": [{"key": "min_role", "match": {"any": roles}}]}}, qdrant)[1]["result"]["points"]
        return [(hit["payload"]["doc_id"], hit["payload"]["category"], hit["payload"]["title"], hit["payload"]["min_role"],
                 round(hit["score"], 3)) for hit in hits]
    top = search(["viewer", "analyst", "admin"])[:3]
    print(*top, sep="\n")
    check("kết quả đầu là tài liệu tín dụng", top[0][1] == "credit", top[0][0])
    check("lọc viewer không trả tài liệu hạn chế", {hit[3] for hit in search(["viewer"])} == {"viewer"})


def main():
    chosen = {"cp2": cp2, "cp3": cp3}.get(sys.argv[1] if len(sys.argv) == 2 else "")
    if chosen is None:
        print(__doc__)
        return 2
    commit = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    print(f"{sys.argv[1].upper()} · {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%SZ} · commit {commit}")
    chosen()
    print("KẾT LUẬN:", "ĐẠT" if not failures else f"{failures} phép kiểm FAIL")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
