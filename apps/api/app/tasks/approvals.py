"""Celery Beat sweep for approvals never decided in time (plan §5 step 4,
§15). Backstops the in-process expiry already performed by SSEApprovalGate
(app/agent/approval_gate.py) -- that in-process wait is lost if the FastAPI
worker holding the paused turn crashes or restarts, which would otherwise
leave the approval stuck in `pending` forever with nothing to resolve it.
"""
import uuid
from datetime import datetime

from app.core.celery_app import celery_app
from app.db.base import SessionLocal
from app.db.models.approval import Approval
from app.db.models.audit_log import AuditLog
from app.db.models.tool_call import ToolCall


@celery_app.task(name="app.tasks.approvals.sweep_expired_approvals")
def sweep_expired_approvals() -> int:
    db = SessionLocal()
    try:
        stale = (
            db.query(Approval)
            .filter(Approval.status == "pending", Approval.expires_at < datetime.utcnow())
            .all()
        )
        for approval in stale:
            approval.status = "expired"
            db.add(approval)

            tool_call = db.get(ToolCall, approval.tool_call_id)
            if tool_call is not None and tool_call.status == "awaiting_approval":
                tool_call.status = "canceled"
                db.add(tool_call)
                db.add(
                    AuditLog(
                        id=uuid.uuid4(),
                        user_id=approval.requested_by,
                        aws_account_id=tool_call.aws_account_id,
                        tool_call_id=tool_call.id,
                        phase="denied",
                        tool_name=tool_call.tool_name,
                        request_params=tool_call.tool_input,
                        result_summary="Approval expired before a decision was made",
                    )
                )
        db.commit()
        return len(stale)
    finally:
        db.close()
