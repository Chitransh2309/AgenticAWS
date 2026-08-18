"""add ondelete cascade/set null to conversation-graph foreign keys

Revision ID: a1b2c3d4e5f6
Revises: 9c0d7f46b124
Create Date: 2026-08-01 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, None] = '9c0d7f46b124'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (constraint_name, source_table, source_column, target_table, ondelete)
_FKS = [
    ("conversations_aws_account_id_fkey", "conversations", "aws_account_id", "aws_accounts", "SET NULL"),
    ("messages_conversation_id_fkey", "messages", "conversation_id", "conversations", "CASCADE"),
    ("tool_calls_conversation_id_fkey", "tool_calls", "conversation_id", "conversations", "CASCADE"),
    ("tool_calls_message_id_fkey", "tool_calls", "message_id", "messages", "SET NULL"),
    ("tool_calls_aws_account_id_fkey", "tool_calls", "aws_account_id", "aws_accounts", "SET NULL"),
    ("approvals_tool_call_id_fkey", "approvals", "tool_call_id", "tool_calls", "CASCADE"),
    ("audit_logs_tool_call_id_fkey", "audit_logs", "tool_call_id", "tool_calls", "SET NULL"),
    ("audit_logs_aws_account_id_fkey", "audit_logs", "aws_account_id", "aws_accounts", "SET NULL"),
]


def upgrade() -> None:
    for name, table, column, target, ondelete in _FKS:
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(name, table, target, [column], ["id"], ondelete=ondelete)


def downgrade() -> None:
    for name, table, column, target, _ in _FKS:
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(name, table, target, [column], ["id"])
