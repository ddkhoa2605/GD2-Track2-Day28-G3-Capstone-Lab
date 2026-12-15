"""Công bố Gold: serving.account_features trong một transaction, sau đó manifests/latest.json."""
from datetime import datetime, timezone

import psycopg
import pyarrow.compute as pc

from pipeline.lake import StepError

COLUMNS = ["account_id", "display_name", "region", "segment", "status", "credit_vnd", "confirmed_orders",
           "confirmed_total_vnd", "open_credit_requests", "gold_version", "published_at"]


def write_serving(rows, version, published_at):
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in COLUMNS[1:])
    with psycopg.connect() as conn, conn.cursor() as cur:  # PG* trong môi trường, vai trò ingest
        cur.executemany(
            f"INSERT INTO serving.account_features ({', '.join(COLUMNS)}) "
            f"VALUES ({', '.join(['%s'] * len(COLUMNS))}) ON CONFLICT (account_id) DO UPDATE SET {updates}",
            [[*(row[c] for c in COLUMNS[:-2]), version, published_at] for row in rows])
        cur.execute("DELETE FROM serving.account_features WHERE NOT (account_id = ANY(%s))",
                    [[row["account_id"] for row in rows]])


def run(lake, lineage, write=write_serving):
    gold = lake.get_json("state/gold.json")
    if gold is None:
        raise StepError(409, "Gold chưa có dữ liệu")
    version = gold["gold_version"]
    facts = lake.read("gold/account_facts", version)
    now = datetime.now(timezone.utc)
    previous = lake.get_json("manifests/latest.json", {})
    changed = previous.get("gold_version") != version
    published_at = now if changed else datetime.fromisoformat(previous["published_at"])
    write(facts.to_pylist(), version, published_at)
    if changed:
        newest = pc.max(lake.read("bronze/cdc")["source_ms"]).as_py()
        delay = max(0.0, now.timestamp() - newest / 1000)
    else:
        delay = previous["cdc_delay_seconds"]
    lake.put_json("manifests/latest.json", {
        "gold_version": version, "region_summary_version": gold["region_summary_version"],
        "published_at": published_at.isoformat(), "cdc_delay_seconds": round(delay, 3),
        "accounts": facts.num_rows, "silver_versions": gold["silver_versions"], "offsets": gold["offsets"]})
    lineage.outputs["serving.account_features"] = {"rows": facts.num_rows, "version": version}
    return {"changed": changed, "gold_version": version, "rows": facts.num_rows}
