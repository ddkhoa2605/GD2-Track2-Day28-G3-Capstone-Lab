"""MCP authorization, validation and safe tool errors."""

import logging
from typing import Annotated

from day28_auth import TOOL_ROLES, allowed
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from prometheus_client import Counter
from pydantic import Field, ValidationError

CALLS = Counter(
    "day28_mcp_calls_total", "MCP requests by outcome", ["tool", "role", "outcome"]
)
AccountID = Annotated[str, Field(pattern=r"^C-[0-9]+$", max_length=64)]
Limit = Annotated[int, Field(strict=True, ge=1, le=100)]


class UserError(ValueError):
    """A fixed, non-sensitive explanation that can be returned to the caller."""


class ApprovalDenied(UserError):
    """A denied write, distinct from an upstream or input error."""


class GatewayMCP(FastMCP):
    def __init__(self, name: str):
        super().__init__(name, host="0.0.0.0", stateless_http=True, json_response=True)

    @property
    def role(self) -> str:
        return self.get_context().request_context.request.state.identity["role"]

    async def call_tool(self, name, arguments):
        role = self.role
        if name not in TOOL_ROLES:
            raise ToolError("Unknown tool")
        if not allowed(role, name):
            CALLS.labels(name, role, "denied").inc()
            raise ToolError("Forbidden: vai trò không có quyền dùng công cụ")
        try:
            result = await super().call_tool(name, arguments)
        except ToolError as exc:
            cause = exc.__cause__
            outcome = "denied" if isinstance(cause, ApprovalDenied) else "error"
            CALLS.labels(name, role, outcome).inc()
            if isinstance(cause, UserError):
                raise ToolError(str(cause)) from None
            if isinstance(cause, ValidationError):
                fields = [str(e["loc"][0]) for e in cause.errors() if e["loc"]]
                raise ToolError("Tham số không hợp lệ: " + ", ".join(fields)) from None
            logging.getLogger(__name__).error(
                "MCP tool %s failed (%s)", name, type(cause).__name__
            )
            raise ToolError(
                "Không thể lấy hoặc ghi dữ liệu. Kiểm tra dịch vụ nguồn."
            ) from None
        CALLS.labels(name, role, "ok").inc()
        return result
