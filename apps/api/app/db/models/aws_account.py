import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID

from app.core.crypto import EncryptedString
from app.db.base import Base


class AwsAccount(Base):
    __tablename__ = "aws_accounts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    alias = Column(String, nullable=False)
    aws_account_id = Column(String, nullable=True)
    role_arn_encrypted = Column(EncryptedString, nullable=True)
    external_id_encrypted = Column(EncryptedString, nullable=True)
    region_default = Column(String, nullable=False, default="us-east-1")
    status = Column(String, nullable=False, default="pending_setup")  # pending_setup/verified/error/revoked
    created_via = Column(String, nullable=False, default="manual")  # cloudformation/manual
    last_verified_at = Column(DateTime, nullable=True)
    last_error = Column(String, nullable=True)
