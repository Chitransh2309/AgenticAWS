import uuid

from sqlalchemy import Column, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID

from app.db.base import Base


class Conversation(Base):
    __tablename__ = "conversations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    aws_account_id = Column(UUID(as_uuid=True), ForeignKey("aws_accounts.id", ondelete="SET NULL"), nullable=True)
    title = Column(String, nullable=True)
    status = Column(String, nullable=False, default="active")
    summary = Column(String, nullable=True)  # Phase 4 rolling memory
