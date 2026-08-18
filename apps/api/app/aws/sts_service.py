"""AWS tool-execution credentials only (plan §3) — entirely unrelated to
the Bedrock API key used to authenticate the LLM call (plan §4).
"""
import json
from datetime import datetime, timedelta, timezone
from uuid import UUID

import boto3
import redis
from botocore.exceptions import ClientError

from app.core.config import settings

_redis_client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)

_CACHE_KEY_PREFIX = "sts_creds:"
_REFRESH_MARGIN_SECONDS = 300


class ConnectionVerificationError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _assume_role(role_arn: str, external_id: str, region: str) -> dict:
    sts = boto3.client("sts", region_name=region)
    try:
        assumed = sts.assume_role(
            RoleArn=role_arn,
            RoleSessionName="agentic-aws",
            ExternalId=external_id,
            DurationSeconds=settings.DEFAULT_ASSUME_ROLE_DURATION_SECONDS,
        )
    except ClientError as exc:
        raise ConnectionVerificationError(f"AssumeRole failed: {exc.response['Error']['Code']}") from exc
    return assumed["Credentials"]


def verify_connection(role_arn: str, external_id: str, region: str) -> dict:
    """sts.assume_role -> get_caller_identity + describe_regions (plan §3 step 4).
    Raises ConnectionVerificationError with a sanitized message on any
    failure — no silent retry."""
    creds = _assume_role(role_arn, external_id, region)
    session = boto3.Session(
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
        region_name=region,
    )
    try:
        identity = session.client("sts").get_caller_identity()
        session.client("ec2").describe_regions()
    except ClientError as exc:
        raise ConnectionVerificationError(f"Baseline access check failed: {exc.response['Error']['Code']}") from exc

    return {"aws_account_id": identity["Account"], "credentials": creds}


def cache_credentials(connection_id: UUID, creds: dict) -> None:
    payload = {
        "AccessKeyId": creds["AccessKeyId"],
        "SecretAccessKey": creds["SecretAccessKey"],
        "SessionToken": creds["SessionToken"],
        "Expiration": creds["Expiration"].isoformat(),
    }
    ttl_seconds = max(int((creds["Expiration"] - datetime.now(timezone.utc)).total_seconds()), 0)
    _redis_client.set(f"{_CACHE_KEY_PREFIX}{connection_id}", json.dumps(payload), ex=ttl_seconds)


def _get_cached_credentials(connection_id: UUID) -> dict | None:
    raw = _redis_client.get(f"{_CACHE_KEY_PREFIX}{connection_id}")
    if raw is None:
        return None
    payload = json.loads(raw)
    expiration = datetime.fromisoformat(payload["Expiration"])
    if expiration - datetime.now(timezone.utc) < timedelta(seconds=_REFRESH_MARGIN_SECONDS):
        return None
    return payload


def get_boto3_client(
    service_name: str, *, connection_id: UUID, role_arn: str, external_id: str, region: str
):
    """Entry point every AWS tool call uses (plan §3 step 5) — transparently
    refreshes near-expiry cached creds."""
    cached = _get_cached_credentials(connection_id)
    if cached is None:
        creds = _assume_role(role_arn, external_id, region)
        cache_credentials(connection_id, creds)
        cached = _get_cached_credentials(connection_id)

    return boto3.client(
        service_name,
        aws_access_key_id=cached["AccessKeyId"],
        aws_secret_access_key=cached["SecretAccessKey"],
        aws_session_token=cached["SessionToken"],
        region_name=region,
    )
