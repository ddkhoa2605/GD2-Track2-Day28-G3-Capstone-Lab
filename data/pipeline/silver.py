"""bronze/cdc -> silver/*: bản mới nhất theo khóa, bỏ dòng đã xóa và tombstone."""
from pipeline.lake import StepError, query

TABLES = {
    "accounts": ("vin.crm.accounts", {"display_name": "VARCHAR", "region": "VARCHAR", "segment": "VARCHAR",
                                      "status": "VARCHAR", "credit_vnd": "BIGINT"}),
    "orders": ("vin.erp.orders", {"account_id": "VARCHAR", "amount_vnd": "BIGINT", "status": "VARCHAR"}),
    "credit_requests": ("vin.erp.credit_requests", {
        "account_id": "VARCHAR", "requested_vnd": "BIGINT", "reason": "VARCHAR", "status": "VARCHAR",
        "idempotency_key": "VARCHAR"}),
}


def build(cdc, topic, columns):
    # TRY_CAST: giá trị không đọc được thành NULL để contract bắt, thay vì làm hỏng cả bước.
    fields = ", ".join(f"TRY_CAST(json_extract_string(after_json, '$.{name}') AS {kind}) AS {name}"
                       for name, kind in (columns | {"updated_at": "TIMESTAMPTZ"}).items())
    return query(f"""
        SELECT key_id AS id, {fields} FROM (
            SELECT *, row_number() OVER (PARTITION BY key_id ORDER BY offset_id DESC) AS n
            FROM cdc WHERE topic = '{topic}' AND op <> 't')
        WHERE n = 1 AND op <> 'd'""", cdc=cdc)


def run(lake, lineage):
    offsets = lake.get_json("state/offsets.json")
    cdc = lake.read("bronze/cdc")
    if cdc is None or offsets is None:
        raise StepError(409, "bronze/cdc chưa có dữ liệu")
    versions, rows = {}, {}
    for name, (topic, columns) in TABLES.items():
        data = build(cdc, topic, columns)
        versions[name], rows[name] = lake.overwrite(f"silver/{name}", data, "id"), data.num_rows
        lineage.outputs[f"silver/{name}"] = {"rows": rows[name], "version": versions[name]}
    lake.put_json("state/silver.json", {"offsets": offsets, "versions": versions})
    return {"changed": True, "rows": rows, "versions": versions}


def snapshot(lake):
    """Ba bảng Silver đúng version mà bước silver vừa chốt."""
    state = lake.get_json("state/silver.json")
    if state is None:
        raise StepError(409, "Silver chưa có dữ liệu")
    return state, {name: lake.read(f"silver/{name}", version) for name, version in state["versions"].items()}
