import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Annotated

from day28_auth.approvals import issue_approval
from pydantic import BaseModel, Field, StringConstraints


class CreditIntent(BaseModel):
    account_id: Annotated[str, StringConstraints(pattern=r"^C-[0-9]+$")]
    requested_vnd: Annotated[int, Field(strict=True, gt=0, le=5_000_000_000)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


def idempotency_key(thread_key: str, intent: CreditIntent) -> str:
    payload = json.dumps([thread_key, intent.model_dump()], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def credit_arguments(thread_key: str, intent: CreditIntent) -> dict:
    return {**intent.model_dump(), "idempotency_key": idempotency_key(thread_key, intent)}


# The two credentials live only during this resume. Never put them in a
# LangGraph state, checkpoint, model message or MCP argument.
approval_credentials: ContextVar[tuple[str, str] | None] = ContextVar(
    "approval_credentials", default=None
)


@contextmanager
def approved_request(identity, authorization, thread_key, pending):
    args = credit_arguments(thread_key, CreditIntent.model_validate(pending))
    proof = issue_approval(identity, args)
    token = approval_credentials.set((authorization, proof))
    try:
        yield
    finally:
        approval_credentials.reset(token)
