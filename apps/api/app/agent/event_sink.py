"""Web AgentEventSink implementation (plan §4, §11.5): writes DB rows and
pushes onto the per-conversation Redis pub/sub channel that the SSE endpoint
forwards from.
"""
import json
import uuid
from uuid import UUID

import redis.asyncio as aioredis
from sqlalchemy.orm import Session

from agentic_core.agent.types import ToolCallProposal
from agentic_core.tools.base import ToolResult
from app.core.config import settings
from app.db.models.audit_log import AuditLog
from app.db.models.job import Job
from app.db.models.tool_call import ToolCall

# Tool names whose immediate boto3 response is only a transition state (e.g.
# EC2 instances reporting "pending", not yet "running") -- these get a
# Celery-backed wait for the terminal state (plan §4, §14), not just the
# initial API response.
_LAUNCH_WAIT_TOOLS = {"ec2_run_instances"}

_redis = aioredis.Redis.from_url(settings.REDIS_URL, decode_responses=True)


def _channel(conversation_id: UUID) -> str:
    return f"conversation:{conversation_id}"


def get_redis_pubsub():
    return _redis.pubsub()


async def publish_event(conversation_id: UUID, event_type: str, data: dict) -> None:
    await _redis.publish(_channel(conversation_id), json.dumps({"event": event_type, "data": data}))


class SSEEventSink:
    def __init__(self, db: Session, conversation_id: UUID, aws_account_id: UUID | None, user_id: UUID):
        self.db = db
        self.conversation_id = conversation_id
        self.aws_account_id = aws_account_id
        self.user_id = user_id

    async def on_token(self, delta: str) -> None:
        await publish_event(self.conversation_id, "token", {"delta": delta})

    async def on_tool_call_proposed(self, proposal: ToolCallProposal) -> None:
        tool_call = ToolCall(
            id=uuid.uuid4(),
            conversation_id=self.conversation_id,
            aws_account_id=self.aws_account_id,
            tool_name=proposal.tool_name,
            tool_input=proposal.arguments,
            requires_approval=proposal.requires_approval,
            status="awaiting_approval" if proposal.requires_approval else "executing",
            llm_tool_call_id=proposal.id,
        )
        self.db.add(tool_call)
        # autoflush is off on this session (db/base.py) -- flush explicitly so
        # the ToolCall row exists before the AuditLog row below references it
        # by id in the same transaction.
        self.db.flush()

        if proposal.requires_approval:
            self.db.add(
                AuditLog(
                    id=uuid.uuid4(),
                    user_id=self.user_id,
                    aws_account_id=self.aws_account_id,
                    tool_call_id=tool_call.id,
                    phase="requested",
                    tool_name=proposal.tool_name,
                    request_params=proposal.arguments,
                )
            )
        self.db.commit()

        await publish_event(
            self.conversation_id,
            "tool_call_proposed",
            {
                "id": proposal.id,
                "tool_call_id": str(tool_call.id),
                "tool_name": proposal.tool_name,
                "arguments": proposal.arguments,
                "requires_approval": proposal.requires_approval,
            },
        )

    async def on_tool_result(self, tool_call_id: str, result: ToolResult) -> None:
        tool_call = (
            self.db.query(ToolCall)
            .filter(ToolCall.llm_tool_call_id == tool_call_id, ToolCall.conversation_id == self.conversation_id)
            .first()
        )
        if tool_call is not None:
            tool_call.status = "succeeded" if result.success else "failed"
            tool_call.result = result.output
            tool_call.error = result.error
            self.db.add(tool_call)
            self.db.add(
                AuditLog(
                    id=uuid.uuid4(),
                    user_id=self.user_id,
                    aws_account_id=self.aws_account_id,
                    tool_call_id=tool_call.id,
                    phase="executed" if result.success else "failed",
                    tool_name=tool_call.tool_name,
                    request_params=tool_call.tool_input,
                    result_summary=json.dumps(result.output)[:500] if result.success else result.error,
                )
            )
            self.db.commit()

            if (
                result.success
                and tool_call.tool_name in _LAUNCH_WAIT_TOOLS
                and self.aws_account_id is not None
                and result.output
            ):
                instance_ids = [i["instance_id"] for i in result.output.get("instances", [])]
                if instance_ids:
                    self._start_launch_wait(tool_call.id, instance_ids)

        await publish_event(
            self.conversation_id,
            "tool_result",
            {"tool_call_id": tool_call_id, "success": result.success, "output": result.output, "error": result.error},
        )

    def _start_launch_wait(self, tool_call_id: UUID, instance_ids: list[str]) -> None:
        # Imported lazily so importing this module doesn't require the Celery
        # task machinery unless a launch-wait is actually being started.
        from app.tasks.ec2_waiter import wait_for_ec2_running

        job = Job(id=uuid.uuid4(), tool_call_id=tool_call_id, job_type="ec2_run_instances_wait", status="pending")
        self.db.add(job)
        self.db.commit()
        self.db.refresh(job)

        wait_for_ec2_running.delay(
            str(job.id), str(self.conversation_id), str(tool_call_id), str(self.aws_account_id), instance_ids
        )

    async def on_error(self, message: str) -> None:
        await publish_event(self.conversation_id, "error", {"message": message})

    async def on_done(self, final_content: str | None) -> None:
        await publish_event(self.conversation_id, "done", {"final_content": final_content})
