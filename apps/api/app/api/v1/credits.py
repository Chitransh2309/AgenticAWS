from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core import credits as credits_service
from app.core.deps import get_current_user, get_db
from app.db.models.credit_ledger import CreditLedger
from app.db.models.user import User
from app.schemas.credits import CreditsResponse, ManualGrantRequest

router = APIRouter(tags=["credits"])


def _credits_response(db: Session, user: User) -> CreditsResponse:
    recent = (
        db.query(CreditLedger)
        .filter(CreditLedger.user_id == user.id)
        .order_by(desc(CreditLedger.created_at))
        .limit(20)
        .all()
    )
    return CreditsResponse(balance_paise=user.credit_balance_paise, recent=recent)


@router.get("/users/me/credits", response_model=CreditsResponse)
def get_my_credits(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> CreditsResponse:
    return _credits_response(db, current_user)


@router.post("/admin/credits/grant", response_model=CreditsResponse)
def grant_credits(
    payload: ManualGrantRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CreditsResponse:
    if current_user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin only")

    target = db.get(User, payload.user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")

    credits_service.grant_manual_topup(db, target, amount_paise=payload.amount_paise, admin_user_id=current_user.id)
    db.commit()
    db.refresh(target)
    return _credits_response(db, target)
