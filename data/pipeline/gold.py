"""Silver đã qua contract -> gold/account_facts và gold/region_summary.

confirmed_* chỉ tính đơn status = 'confirmed' (docs/business-rules.md).
"""
from pipeline import silver
from pipeline.lake import StepError, query

ACCOUNT_FACTS = """
    SELECT a.id AS account_id, a.display_name, a.region, a.segment, a.status, a.credit_vnd,
           coalesce(o.n, 0)::BIGINT AS confirmed_orders,
           coalesce(o.total, 0)::BIGINT AS confirmed_total_vnd,
           coalesce(r.n, 0)::BIGINT AS open_credit_requests
    FROM accounts a
    LEFT JOIN (SELECT account_id, count(*) AS n, sum(amount_vnd) AS total
               FROM orders WHERE status = 'confirmed' GROUP BY account_id) o ON o.account_id = a.id
    LEFT JOIN (SELECT account_id, count(*) AS n
               FROM credit_requests WHERE status = 'submitted' GROUP BY account_id) r ON r.account_id = a.id"""
REGION_SUMMARY = """
    SELECT region, count(*)::BIGINT AS accounts, sum(credit_vnd)::BIGINT AS credit_vnd,
           sum(confirmed_orders)::BIGINT AS confirmed_orders,
           sum(confirmed_total_vnd)::BIGINT AS confirmed_total_vnd,
           sum(open_credit_requests)::BIGINT AS open_credit_requests
    FROM facts GROUP BY region"""


def run(lake, lineage):
    state, views = silver.snapshot(lake)
    verdict = lake.get_json("contracts/latest.json", {})
    if not verdict.get("ok") or verdict["versions"] != state["versions"]:
        raise StepError(409, "Silver hiện tại chưa đạt contract, không dựng Gold")
    facts = query(ACCOUNT_FACTS, **views)
    regions = query(REGION_SUMMARY, facts=facts)
    version = lake.overwrite("gold/account_facts", facts, "account_id")
    region_version = lake.overwrite("gold/region_summary", regions, "region")
    lineage.outputs["gold/account_facts"] = {"rows": facts.num_rows, "version": version}
    lineage.outputs["gold/region_summary"] = {"rows": regions.num_rows, "version": region_version}
    lake.put_json("state/gold.json", {"offsets": state["offsets"], "silver_versions": state["versions"],
                                      "gold_version": version, "region_summary_version": region_version})
    return {"changed": True, "gold_version": version, "rows": facts.num_rows}
