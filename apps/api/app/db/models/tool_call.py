import uuid

from sqlalchemy import Boolean, Column, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.db.base import Base


class ToolCall(Base):
    __tablename__ = "tool_calls"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id = Column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    message_id = Column(UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL"), nullable=True)
    aws_account_id = Column(UUID(as_uuid=True), ForeignKey("aws_accounts.id", ondelete="SET NULL"), nullable=True)
    tool_name = Column(String, nullable=False)
    tool_input = Column(JSONB, nullable=False)
    requires_approval = Column(Boolean, nullable=False, default=True)
    status = Column(
        String, nullable=False, default="proposed"
    )  # proposed/awaiting_approval/approved/denied/executing/succeeded/failed/canceled
    result = Column(JSONB, nullable=True)
    error = Column(String, nullable=True)
    llm_tool_call_id = Column(String, nullable=True)  # OpenAI-style call_... id
    celery_task_id = Column(String, nullable=True)
