from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    aws_account_id: UUID | None
    tool_call_id: UUID | None
    phase: str
    tool_name: str | None
    request_params: dict[str, Any] | None
    result_summary: str | None
    aws_request_id: str | None
    ip_address: str | None
    created_at: datetime
