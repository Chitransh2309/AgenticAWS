"""Celery task wrapping agentic_core.waiters.poller.poll_until (plan §4,
§11.6, §14) to wait for freshly-launched EC2 instances to reach `running`.
`ec2_run_instances` itself returns immediately with the initial transition
state (matching ec2_start_instances/ec2_stop_instances' existing "don't
block" convention) -- this task is what actually watches for the instances
to finish booting, reporting progress back over the same per-conversation
Redis pub/sub channel the SSE endpoint already forwards from (`job_progress`
event).
"""
import asyncio
import json
import uuid

from botocore.exceptions import ClientError
import redis

from agentic_core.waiters.poller import PollProgress, poll_until
from app.aws import sts_service
from app.core.celery_app import celery_app
from app.core.config import settings
from app.db.base import SessionLocal
from app.db.models.audit_log import AuditLog
from app.db.models.aws_account import AwsAccount
from app.db.models.job import Job
from app.db.models.tool_call import ToolCall

_redis = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)


def _publish(conversation_id: str, event_type: str, data: dict) -> None:
    _redis.publish(f"conversation:{conversation_id}", json.dumps({"event": event_type, "data": data}))


@celery_app.task(name="app.tasks.ec2_waiter.wait_for_ec2_running", bind=True)
def wait_for_ec2_running(
    self,
    job_id: str,
    conversation_id: str,
    tool_call_id: str,
    aws_account_id: str,
    instance_ids: list[str],
) -> None:
    db = SessionLocal()
    try:
        job = db.get(Job, uuid.UUID(job_id))
        account = db.get(AwsAccount, uuid.UUID(aws_account_id))
        if job is None or account is None:
            return

        job.status = "running"
        job.celery_task_id = self.request.id
        db.add(job)
        db.commit()

        def _describe() -> dict:
            client = sts_service.get_boto3_client(
                "ec2",
                connection_id=account.id,
                role_arn=account.role_arn_encrypted,
                external_id=account.external_id_encrypted,
                region=account.region_default,
            )
            response = client.describe_instances(InstanceIds=instance_ids)
            return {
                i["InstanceId"]: i["State"]["Name"]
                for r in response["Reservations"]
                for i in r["Instances"]
            }

        def _acceptor(states: dict) -> bool:
            return bool(states) and all(s == "running" for s in states.values())

        def _on_progress(p: PollProgress) -> None:
            job.progress = {"attempt": p.attempt, "max_attempts": p.max_attempts, "last_state": p.last_state}
            db.add(job)
            db.commit()
            _publish(
                conversation_id,
                "job_progress",
                {"job_id": job_id, "tool_call_id": tool_call_id, "status": "running", "progress": job.progress},
            )

        try:
            result = asyncio.run(
                poll_until(_describe, _acceptor, delay_seconds=5.0, max_attempts=36, on_progress=_on_progress)
            )
            job.status = "succeeded" if result.success else "failed"
            job.result = result.output
            job.error = result.error
        except ClientError as exc:
            job.status = "failed"
            job.error = exc.response["Error"]["Message"]

        db.add(job)

        tool_call = db.get(ToolCall, uuid.UUID(tool_call_id))
        if tool_call is not None:
            merged = dict(tool_call.result or {})
            merged["wait_result"] = job.result if job.status == "succeeded" else {"error": job.error}
            tool_call.result = merged
            db.add(tool_call)
            db.add(
                AuditLog(
                    id=uuid.uuid4(),
                    user_id=account.user_id,
                    aws_account_id=account.id,
                    tool_call_id=tool_call.id,
                    phase="executed" if job.status == "succeeded" else "failed",
                    tool_name="ec2_run_instances_wait",
                    request_params={"instance_ids": instance_ids},
                    result_summary=json.dumps(job.result)[:500] if job.status == "succeeded" else job.error,
                )
            )

        db.commit()
        _publish(
            conversation_id,
            "job_progress",
            {
                "job_id": job_id,
                "tool_call_id": tool_call_id,
                "status": job.status,
                "result": job.result,
                "error": job.error,
            },
        )
    finally:
        db.close()
