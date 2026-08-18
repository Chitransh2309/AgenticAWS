"""Credit metering (plan §5A) — web-only, unrelated to agentic_core/the CLI.

1 credit = 1 paisa (₹0.01). Cost is computed from gpt-oss-120b's known USD
token pricing, converted to paise via a fixed, manually-updated exchange rate
(no live forex dependency, so users see stable pricing).
"""
import uuid
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.credit_ledger import CreditLedger
from app.db.models.user import User

# gpt-oss-120b via Bedrock Mantle: $0.15 / $0.62 per MTok (input/output).
PRICE_USD_PER_TOKEN_IN = 0.15 / 1_000_000
PRICE_USD_PER_TOKEN_OUT = 0.62 / 1_000_000


def compute_cost_paise(prompt_tokens: int, completion_tokens: int) -> int:
    cost_usd = prompt_tokens * PRICE_USD_PER_TOKEN_IN + completion_tokens * PRICE_USD_PER_TOKEN_OUT
    return round(cost_usd * settings.EXCHANGE_RATE_USD_INR * 100)


def has_credits(user: User) -> bool:
    return user.credit_balance_paise > 0


def _write_ledger_entry(
    db: Session,
    *,
    user: User,
    delta_paise: int,
    reason: str,
    message_id: UUID | None = None,
    created_by: UUID | None = None,
) -> CreditLedger:
    user.credit_balance_paise += delta_paise
    entry = CreditLedger(
        id=uuid.uuid4(),
        user_id=user.id,
        delta_paise=delta_paise,
        reason=reason,
        message_id=message_id,
        balance_after_paise=user.credit_balance_paise,
        created_at=datetime.utcnow(),
        created_by=created_by,
    )
    db.add(entry)
    db.add(user)
    return entry


def grant_signup_bonus(db: Session, user: User) -> CreditLedger:
    return _write_ledger_entry(db, user=user, delta_paise=settings.SIGNUP_BONUS_CREDITS, reason="signup_bonus")


def deduct_for_usage(db: Session, user: User, *, prompt_tokens: int, completion_tokens: int, message_id: UUID) -> CreditLedger:
    cost_paise = compute_cost_paise(prompt_tokens, completion_tokens)
    return _write_ledger_entry(db, user=user, delta_paise=-cost_paise, reason="llm_usage", message_id=message_id)


def grant_manual_topup(db: Session, user: User, *, amount_paise: int, admin_user_id: UUID) -> CreditLedger:
    return _write_ledger_entry(
        db, user=user, delta_paise=amount_paise, reason="manual_topup", created_by=admin_user_id
    )
