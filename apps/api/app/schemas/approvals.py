from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ApprovalDecideRequest(BaseModel):
    approved: bool
    reason: str | None = None


class PendingApprovalResponse(BaseModel):
    approval_id: UUID
    tool_call_id: UUID
    tool_name: str
    arguments: dict[str, Any]


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tool_call_id: UUID
    status: str
    decided_by: UUID | None
    decided_at: datetime | None
    reason: str | None
    expires_at: datetime | None
