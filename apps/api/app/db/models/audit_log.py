import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.db.base import Base


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    # SET NULL (not CASCADE): audit_logs is an append-only record that must
    # outlive the conversation/connection it was about -- deleting a
    # connection or conversation should never silently erase audit history.
    aws_account_id = Column(UUID(as_uuid=True), ForeignKey("aws_accounts.id", ondelete="SET NULL"), nullable=True)
    tool_call_id = Column(UUID(as_uuid=True), ForeignKey("tool_calls.id", ondelete="SET NULL"), nullable=True)
    phase = Column(String, nullable=False)  # requested/approved/denied/executed/failed
    tool_name = Column(String, nullable=True)
    request_params = Column(JSONB, nullable=True)
    result_summary = Column(String, nullable=True)
    aws_request_id = Column(String, nullable=True)
    ip_address = Column(String, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
