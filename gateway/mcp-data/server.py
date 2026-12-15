import os
from typing import Annotated, Literal

import httpx
from pydantic import Field
from shared.db import connect
from shared.tools import AccountID, GatewayMCP, Limit, UserError
from shared.web import AuthenticatedApp, required

mcp = GatewayMCP("mcp-data")
DATASETS = {
    "crm.accounts": "Hồ sơ khách hàng, vùng, phân khúc và hạn mức hiện tại (VND)",
    "erp.orders": "Đơn hàng, giá trị VND và trạng thái",
    "erp.credit_requests": "Yêu cầu nâng hạn mức và trạng thái xử lý",
    "gold.account_facts": "Hạn mức và doanh thu xác nhận theo khách ở bản Gold đã công bố",
    "gold.region_summary": "Tổng hợp theo vùng ở bản Gold đã công bố",
    "docs": "Tài liệu chính sách được phân quyền theo min_role",
}


@mcp.tool()
async def describe_dataset(name: str | None = None) -> dict[str, object]:
    """Mọi vai trò. Liệt kê nguồn dữ liệu hoặc mô tả một nguồn theo name, ví dụ crm.accounts."""
    if name is None:
        return {"datasets": DATASETS}
    if name not in DATASETS:
        raise UserError("Không tìm thấy bộ dữ liệu")
    return {"name": name, "description": DATASETS[name]}


@mcp.tool()
async def read_crm(
    account_id: AccountID | None = None,
    region: Annotated[str, Field(min_length=1, max_length=128)] | None = None,
    segment: Literal["sme", "mid", "enterprise"] | None = None,
    limit: Limit = 20,
) -> dict[str, object]:
    """Viewer/analyst/admin. Đọc hạn mức hiện tại trực tiếp từ CRM.
    Lọc theo account_id, region, segment tùy chọn. limit từ 1 đến 100.
    """
    async with await connect() as db:
        cursor = await db.execute(
            """SELECT id, display_name, region, segment, status, credit_vnd, updated_at::text
               FROM crm.accounts
               WHERE (%s::text IS NULL OR id=%s)
                 AND (%s::text IS NULL OR region=%s)
                 AND (%s::text IS NULL OR segment=%s)
               ORDER BY id LIMIT %s""",
            (account_id, account_id, region, region, segment, segment, limit),
        )
        return {"accounts": await cursor.fetchall()}


@mcp.tool()
async def read_erp(
    account_id: AccountID | None = None,
    kind: Literal["orders", "credit_requests"] = "orders",
    status: Literal["draft", "confirmed", "paid", "submitted", "approved", "rejected"]
    | None = None,
    limit: Limit = 20,
) -> dict[str, object]:
    """Chỉ analyst/admin. Chọn kind=orders để xem đơn hoặc credit_requests để xem yêu cầu.
    Lọc theo account_id, status tùy chọn. limit từ 1 đến 100.
    """
    if kind == "orders":
        query = "SELECT id, account_id, amount_vnd, status, updated_at::text FROM erp.orders"
    else:
        query = """SELECT id, account_id, requested_vnd, reason, status, updated_at::text
                   FROM erp.credit_requests"""
    async with await connect() as db:
        cursor = await db.execute(
            query
            + """ WHERE (%s::text IS NULL OR account_id=%s)
                          AND (%s::text IS NULL OR status=%s)
                        ORDER BY updated_at DESC, id LIMIT %s""",
            (account_id, account_id, status, status, limit),
        )
        return {kind: await cursor.fetchall()}


async def pipeline(path: str, **params):
    async with httpx.AsyncClient(
        base_url=os.getenv("PIPELINE_URL", "http://pipeline:28116"),
        headers={"Authorization": "Bearer " + required("PIPELINE_TOKEN")},
        timeout=10,
    ) as client:
        response = await client.get(path, params=params)
        if response.status_code == 404:
            raise UserError("Chưa tìm thấy dữ liệu đã công bố")
        response.raise_for_status()
        return response.json()


@mcp.tool()
async def query_gold(
    view: Literal["account_facts", "region_summary"] = "account_facts",
    account_id: AccountID | None = None,
) -> dict[str, object]:
    """Viewer/analyst/admin. Lấy doanh thu đã công bố, luôn trích gold_version.
    Chọn account_facts với account_id hoặc region_summary cho toàn bộ vùng.
    """
    if view == "account_facts" and not account_id:
        raise UserError("Cần account_id cho account_facts")
    if view == "region_summary" and account_id:
        raise UserError("region_summary không lọc theo account_id")
    result = await pipeline(
        f"/facts/{account_id}" if account_id else "/gold/region_summary"
    )
    # Do not mix facts and a version fetched in a later request during a publish.
    if not isinstance(result, dict) or result.get("gold_version") is None:
        raise UserError("Thiếu gold_version trong phản hồi Gold")
    return result


@mcp.tool()
async def get_lineage(limit: Limit = 10) -> dict[str, object]:
    """Viewer/analyst/admin. Xem nguồn gốc dữ liệu qua 1–100 sự kiện pipeline gần nhất."""
    result = await pipeline("/lineage/events", limit=limit)
    if isinstance(result, list):
        result = {"events": result}
    if result.get("gold_version") is None:
        result["gold_version"] = (await pipeline("/publication"))["gold_version"]
    return result


app = AuthenticatedApp(mcp.streamable_http_app())
