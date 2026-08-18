import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.db.base import Base


class Message(Base):
    __tablename__ = "messages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id = Column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role = Column(String, nullable=False)  # user/assistant/tool/system
    # OpenAI chat-message shape: {"content": str|None, "tool_calls": [...] , "tool_call_id": str}
    content = Column(JSONB, nullable=False)
    token_usage = Column(JSONB, nullable=True)  # {"prompt_tokens": int, "completion_tokens": int}
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
