"""Use the short tool names from docs/API-SPEC.md."""

HUMANS = frozenset({"viewer", "analyst", "admin"})
ROLES = HUMANS | {"research"}
PRIVILEGED = frozenset({"analyst", "admin"})
# LiteLLM relays this exact MCP error for both unknown and role-filtered IDs.
DOCUMENT_NOT_VISIBLE = "Không tìm thấy tài liệu"
TOOL_ROLES = {
    "describe_dataset": ROLES,
    "read_crm": HUMANS,
    "read_erp": PRIVILEGED,
    "query_gold": HUMANS,
    "get_lineage": HUMANS,
    "search_documents": ROLES,
    "get_document": ROLES,
    "create_credit_request": PRIVILEGED,
    "run_python": HUMANS,
    "ask_research_agent": PRIVILEGED,
}


def allowed(role: str, tool: str) -> bool:
    return role in TOOL_ROLES.get(tool, ())


def document_roles(role: str) -> list[str]:
    # A2A is callable only by analyst/admin. Never give research admin documents.
    return {
        "viewer": ["viewer"],
        "analyst": ["viewer", "analyst"],
        "admin": ["viewer", "analyst", "admin"],
        "research": ["viewer", "analyst"],
    }[role]
