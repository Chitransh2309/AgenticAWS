import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.db.models.audit_log import AuditLog
from app.db.models.user import User
from app.schemas.audit import AuditLogResponse

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("", response_model=list[AuditLogResponse])
def list_audit_logs(
    aws_account_id: uuid.UUID | None = None,
    tool_name: str | None = None,
    phase: str | None = None,
    limit: int = 100,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AuditLog]:
    query = db.query(AuditLog).filter(AuditLog.user_id == current_user.id)
    if aws_account_id is not None:
        query = query.filter(AuditLog.aws_account_id == aws_account_id)
    if tool_name is not None:
        query = query.filter(AuditLog.tool_name == tool_name)
    if phase is not None:
        query = query.filter(AuditLog.phase == phase)
    return query.order_by(AuditLog.created_at.desc()).limit(min(limit, 500)).all()


@router.get("/{audit_log_id}", response_model=AuditLogResponse)
def get_audit_log(
    audit_log_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuditLog:
    entry = db.get(AuditLog, audit_log_id)
    if entry is None or entry.user_id != current_user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Audit log entry not found")
    return entry
