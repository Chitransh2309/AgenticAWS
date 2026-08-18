from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class CreditLedgerEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    delta_paise: int
    reason: str
    balance_after_paise: int
    created_at: datetime


class CreditsResponse(BaseModel):
    balance_paise: int
    recent: list[CreditLedgerEntry]


class ManualGrantRequest(BaseModel):
    user_id: UUID
    amount_paise: int
    note: str | None = None
