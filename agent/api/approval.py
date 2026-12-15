import hashlib
import json
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints


class CreditIntent(BaseModel):
    account_id: Annotated[str, StringConstraints(pattern=r"^C-[0-9]+$")]
    requested_vnd: Annotated[int, Field(strict=True, gt=0, le=5_000_000_000)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


def idempotency_key(thread_key: str, intent: CreditIntent) -> str:
    payload = json.dumps([thread_key, intent.model_dump()], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()
