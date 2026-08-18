from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ConnectionCreateRequest(BaseModel):
    alias: str
    region_default: str = "us-east-1"


class ConnectionCreateResponse(BaseModel):
    id: UUID
    external_id: str
    cfn_launch_url: str
    manual_arn_note: str


class ConnectionVerifyRequest(BaseModel):
    role_arn: str


class ConnectionUpdateRequest(BaseModel):
    alias: str | None = None
    region_default: str | None = None


class ConnectionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    alias: str
    aws_account_id: str | None
    region_default: str
    status: str
    created_via: str
    last_verified_at: datetime | None
    last_error: str | None
