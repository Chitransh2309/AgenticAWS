import json
import uuid
from datetime import datetime

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.agent.approval_gate import decision_channel
from app.core.config import settings
from app.core.deps import get_current_user, get_db
from app.db.models.approval import Approval
from app.db.models.audit_log import AuditLog
from app.db.models.tool_call import ToolCall
from app.db.models.user import User
from app.schemas.approvals import ApprovalDecideRequest, ApprovalResponse

router = APIRouter(prefix="/approvals", tags=["approvals"])
_redis = aioredis.Redis.from_url(settings.REDIS_URL, decode_responses=True)


def _get_owned_approval(db: Session, approval_id: uuid.UUID, user: User) -> Approval:
    approval = db.get(Approval, approval_id)
    if approval is None or approval.requested_by != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Approval not found")
    return approval


@router.get("", response_model=list[ApprovalResponse])
def list_approvals(
    status_filter: str | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Approval]:
    query = db.query(Approval).filter(Approval.requested_by == current_user.id)
    if status_filter:
        query = query.filter(Approval.status == status_filter)
    return query.all()


@router.get("/{approval_id}", response_model=ApprovalResponse)
def get_approval(
    approval_id: uuid.UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Approval:
    return _get_owned_approval(db, approval_id, current_user)


@router.post("/{approval_id}/decide", response_model=ApprovalResponse)
async def decide_approval(
    approval_id: uuid.UUID,
    payload: ApprovalDecideRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Approval:
    approval = _get_owned_approval(db, approval_id, current_user)
    if approval.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Approval already {approval.status}")

    approval.status = "approved" if payload.approved else "denied"
    approval.decided_by = current_user.id
    approval.decided_at = datetime.utcnow()
    approval.reason = payload.reason
    db.add(approval)

    tool_call = db.get(ToolCall, approval.tool_call_id)
    db.add(
        AuditLog(
            id=uuid.uuid4(),
            user_id=current_user.id,
            tool_call_id=tool_call.id if tool_call else None,
            phase="approved" if payload.approved else "denied",
            tool_name=tool_call.tool_name if tool_call else None,
            request_params=tool_call.tool_input if tool_call else None,
        )
    )
    db.commit()
    db.refresh(approval)

    await _redis.publish(
        decision_channel(approval.id), json.dumps({"approved": payload.approved, "reason": payload.reason})
    )

    return approval
