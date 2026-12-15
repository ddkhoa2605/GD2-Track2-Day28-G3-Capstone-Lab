import hashlib
from typing import Annotated

from day28_auth.approvals import HEADER, approved
from pydantic import Field, StringConstraints
from shared.db import connect
from shared.tools import AccountID, ApprovalDenied, GatewayMCP, UserError
from shared.web import AuthenticatedApp

mcp = GatewayMCP("mcp-actions")


@mcp.tool()
async def create_credit_request(
    account_id: AccountID,
    requested_vnd: Annotated[int, Field(strict=True, gt=0, le=5_000_000_000)],
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ],
    idempotency_key: Annotated[
        str, Field(min_length=8, max_length=80, pattern=r"^\S+$")
    ],
) -> dict[str, object]:
    """Chỉ analyst/admin sau khi duyệt. Gửi yêu cầu nâng hạn mức cho account_id,
    số tiền requested_vnd (1 VND đến 5 tỷ VND), reason và idempotency_key ổn định 8–80 ký tự.
    Gửi lại cùng ý định phải dùng lại chính khóa đó.
    """
    request = mcp.get_context().request_context.request
    proofs = request.headers.getlist(HEADER)
    arguments = {
        "account_id": account_id,
        "requested_vnd": requested_vnd,
        "reason": reason,
        "idempotency_key": idempotency_key,
    }
    if len(proofs) != 1 or not approved(proofs[0], request.state.identity, arguments):
        raise ApprovalDenied("Forbidden: thiếu phê duyệt hợp lệ cho yêu cầu này")
    digest = hashlib.sha256(idempotency_key.encode()).digest()
    request_id = f"R-{int.from_bytes(digest[:12], 'big')}"
    async with await connect(read_only=False) as db:
        account = await db.execute(
            "SELECT 1 FROM crm.accounts WHERE id=%s", (account_id,)
        )
        if not await account.fetchone():
            raise UserError("Khách hàng không tồn tại")
        # The UNIQUE constraint serializes concurrent retries. A separate SELECT
        # gets a fresh snapshot after a winning transaction commits (READ COMMITTED).
        cursor = await db.execute(
            """INSERT INTO erp.credit_requests
                (id, account_id, requested_vnd, reason, status, idempotency_key, updated_at)
               VALUES (%s, %s, %s, %s, 'submitted', %s, CURRENT_TIMESTAMP)
               ON CONFLICT (idempotency_key) DO NOTHING RETURNING id, status""",
            (request_id, account_id, requested_vnd, reason, idempotency_key),
        )
        row = await cursor.fetchone()
        created = row is not None
        if not created:
            cursor = await db.execute(
                """SELECT id, status, account_id, requested_vnd, reason
                   FROM erp.credit_requests WHERE idempotency_key=%s""",
                (idempotency_key,),
            )
            row = await cursor.fetchone()
            if not row or (row["account_id"], row["requested_vnd"], row["reason"]) != (
                account_id,
                requested_vnd,
                reason,
            ):
                raise UserError("Khóa đã được dùng cho một yêu cầu khác")
        return {
            "request_id": row["id"],
            "status": row["status"],
            "created": created,
            "idempotent_replay": not created,
        }


app = AuthenticatedApp(mcp.streamable_http_app())
