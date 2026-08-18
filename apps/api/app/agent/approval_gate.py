"""Web ApprovalGate implementation (plan §4, §5, §15): writes an `approvals`
row, emits SSE `approval_required`, then awaits a decision delivered via a
Redis pub/sub channel — this genuinely handles the decision landing on a
different request/worker than the one holding the paused turn, since it's
a real subscribe/wait rather than an in-process future.
"""
import asyncio
import json
import uuid
from datetime import datetime, timedelta
from uuid import UUID

import redis.asyncio as aioredis
from sqlalchemy.orm import Session

from app.agent.event_sink import publish_event
from agentic_core.agent.types import ApprovalDecision, ToolCallProposal
from app.core.config import settings
from app.db.models.approval import Approval
from app.db.models.tool_call import ToolCall

_redis = aioredis.Redis.from_url(settings.REDIS_URL, decode_responses=True)

_POLL_INTERVAL_SECONDS = 5


def decision_channel(approval_id: UUID) -> str:
    return f"approval_decision:{approval_id}"


class SSEApprovalGate:
    def __init__(self, db: Session, conversation_id: UUID, user_id: UUID):
        self.db = db
        self.conversation_id = conversation_id
        self.user_id = user_id

    async def request_approval(self, proposal: ToolCallProposal) -> ApprovalDecision:
        tool_call = (
            self.db.query(ToolCall)
            .filter(ToolCall.llm_tool_call_id == proposal.id, ToolCall.conversation_id == self.conversation_id)
            .first()
        )

        expires_at = datetime.utcnow() + timedelta(minutes=settings.APPROVAL_EXPIRY_MINUTES)
        approval = Approval(
            id=uuid.uuid4(),
            tool_call_id=tool_call.id,
            requested_by=self.user_id,
            status="pending",
            expires_at=expires_at,
        )
        self.db.add(approval)
        self.db.commit()
        self.db.refresh(approval)

        await publish_event(
            self.conversation_id,
            "approval_required",
            {
                "approval_id": str(approval.id),
                "tool_call_id": str(tool_call.id),
                "tool_name": proposal.tool_name,
                "arguments": proposal.arguments,
            },
        )

        pubsub = _redis.pubsub()
        await pubsub.subscribe(decision_channel(approval.id))
        try:
            deadline = asyncio.get_event_loop().time() + settings.APPROVAL_EXPIRY_MINUTES * 60
            while True:
                remaining = deadline - asyncio.get_event_loop().time()
                if remaining <= 0:
                    break
                message = await pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=min(remaining, _POLL_INTERVAL_SECONDS)
                )
                if message is not None:
                    payload = json.loads(message["data"])
                    return ApprovalDecision(approved=payload["approved"], reason=payload.get("reason"))
        finally:
            await pubsub.unsubscribe(decision_channel(approval.id))
            await pubsub.aclose()

        self.db.refresh(approval)
        if approval.status == "pending":
            approval.status = "expired"
            self.db.add(approval)
            self.db.commit()
        return ApprovalDecision(approved=False, reason="Approval expired")
