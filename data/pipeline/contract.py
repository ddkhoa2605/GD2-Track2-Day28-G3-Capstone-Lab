"""Chạy data contract YAML trên Silver. Vi phạm: báo cáo + quarantine + HTTP 422."""
import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path

import yaml

from pipeline import silver
from pipeline.lake import StepError, query

CONTRACTS = Path(os.environ.get("CONTRACTS_DIR") or Path(__file__).resolve().parent.parent / "contracts")
COUNT = "SELECT count(*) FROM"


def load(name):
    raw = (CONTRACTS / f"{name}.yaml").read_bytes()
    return yaml.safe_load(raw), hashlib.sha256(raw).hexdigest()


def plain(row):
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in row.items()}


def evaluate(document, views):
    failed, total = [], 0
    for dataset in document["schema"]:
        for check in dataset["quality"]:
            total += 1
            sql = check["query"]
            count = query(sql, **views).column(0)[0].as_py()
            if count != check["mustBe"]:
                sample = query(f"SELECT * FROM{sql.removeprefix(COUNT)} LIMIT 20", **views).to_pylist() \
                    if sql.startswith(COUNT) else []
                failed.append({"dataset": dataset["name"], "check": check["name"],
                               "violations": count, "sample": [plain(row) for row in sample]})
    return total, failed


def enforce(lake, contract, views, context, metrics, latest):
    """Ghi báo cáo; ném 422 nếu có vi phạm. `latest` là file kết luận gần nhất của contract này."""
    document, sha = load(contract)
    total, failed = evaluate(document, views)
    at = datetime.now(timezone.utc)
    report = {"contract": document["id"], "contract_version": document["version"], "contract_sha": sha,
              "checked_at": at.isoformat(), "ok": not failed, "checks": total,
              "failed": [{k: v for k, v in item.items() if k != "sample"} for item in failed], **context}
    stem = f"{contract}/{at:%Y%m%dT%H%M%S%f}.json"
    if failed:
        # Quarantine trước, kết luận sau: đã có kết luận "từ chối" thì chắc chắn có bản quarantine.
        lake.put_json(f"quarantine/{stem}", {**report, "failed": failed})
    lake.put_json(f"contracts/{stem}", report)
    lake.put_json(latest, report)
    if failed:
        for item in failed:
            metrics.contract_failure.labels(item["check"]).inc()
        raise StepError(422, "dữ liệu vi phạm contract, giữ nguyên bản đã công bố",
                        failed=report["failed"], quarantine=f"quarantine/{stem}")
    return {"ok": True, "changed": True, "checks": total}


def run(lake, lineage, metrics):
    state, views = silver.snapshot(lake)
    result = enforce(lake, "silver", views, state, metrics, "contracts/latest.json")
    lineage.outputs["contracts/silver"] = {"rows": result["checks"]}
    return result
