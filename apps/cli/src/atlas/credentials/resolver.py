"""AWS profile/region/assume-role -> ToolContext (plan §13). Entirely
independent of the [llm] block's Bedrock API key -- this only concerns
credentials used to actually execute EC2/S3/etc. boto3 calls, sourced from
the user's own ~/.aws/credentials, never CloudFormation/External-ID (that
machinery solves a cross-account trust problem that doesn't exist for a
local single-user process, plan §13).
"""
import configparser
import os
from pathlib import Path

import boto3
from agentic_core.tools.base import ToolContext
from botocore.exceptions import ClientError


class ConnectionError_(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def write_credentials_profile(
    profile_name: str, *, access_key_id: str, secret_access_key: str, session_token: str | None = None
) -> Path:
    """Writes/overwrites one profile section in ~/.aws/credentials using the
    same plain INI format boto3/the AWS CLI already read and write -- lets
    `atlas connect add` create a working AWS profile with no dependency on
    the AWS CLI being installed at all. Doesn't preserve comments across a
    rewrite (unlike atlas's own tomlkit-based config.toml) since this file
    is conventionally comment-free machine output in the first place.
    """
    path = Path.home() / ".aws" / "credentials"
    path.parent.mkdir(parents=True, exist_ok=True)

    parser = configparser.ConfigParser()
    if path.exists():
        parser.read(path)

    if not parser.has_section(profile_name):
        parser.add_section(profile_name)
    parser[profile_name]["aws_access_key_id"] = access_key_id
    parser[profile_name]["aws_secret_access_key"] = secret_access_key
    if session_token:
        parser[profile_name]["aws_session_token"] = session_token
    elif parser.has_option(profile_name, "aws_session_token"):
        parser.remove_option(profile_name, "aws_session_token")

    with open(path, "w") as f:
        parser.write(f)

    try:
        os.chmod(path, 0o600)
    except OSError:
        pass  # best-effort -- Windows doesn't honor POSIX permission bits anyway

    return path


def verify_connection(*, aws_profile: str, region: str, assume_role_arn: str = "") -> dict:
    """Same verification shape as the web app's verify_connection() (plan §13):
    boto3.Session -> optional sts.assume_role -> get_caller_identity +
    describe_regions."""
    try:
        session = boto3.Session(profile_name=aws_profile or None, region_name=region)
        if assume_role_arn:
            sts = session.client("sts")
            assumed = sts.assume_role(RoleArn=assume_role_arn, RoleSessionName="atlas-cli")
            creds = assumed["Credentials"]
            session = boto3.Session(
                aws_access_key_id=creds["AccessKeyId"],
                aws_secret_access_key=creds["SecretAccessKey"],
                aws_session_token=creds["SessionToken"],
                region_name=region,
            )
        identity = session.client("sts").get_caller_identity()
        session.client("ec2").describe_regions()
    except ClientError as exc:
        raise ConnectionError_(exc.response["Error"]["Code"]) from exc
    except Exception as exc:  # profile not found, no credentials configured, etc.
        raise ConnectionError_(str(exc)) from exc

    return {"account_id": identity["Account"], "arn": identity["Arn"]}


def build_tool_context(*, aws_profile: str, region: str, assume_role_arn: str = "") -> ToolContext:
    """Resolved once at REPL startup or on /connection switch (plan §13).
    agentic_core's tool code cannot tell this apart from the web app's
    Redis-cached AssumeRole creds -- both produce the identical ToolContext
    shape.

    Everything here -- session construction, not just the identity check --
    is wrapped into ConnectionError_ (matching verify_connection() above),
    since repl/loop.py's _resolve_ctx only catches that type; letting a raw
    ProfileNotFound/ClientError escape here would crash the whole REPL
    startup with a traceback instead of the clean error message it already
    knows how to print."""
    try:
        session = boto3.Session(profile_name=aws_profile or None, region_name=region)

        if assume_role_arn:

            def _client(service: str):
                sts = session.client("sts")
                assumed = sts.assume_role(RoleArn=assume_role_arn, RoleSessionName="atlas-cli")
                creds = assumed["Credentials"]
                return boto3.client(
                    service,
                    aws_access_key_id=creds["AccessKeyId"],
                    aws_secret_access_key=creds["SecretAccessKey"],
                    aws_session_token=creds["SessionToken"],
                    region_name=region,
                )
        else:

            def _client(service: str):
                return session.client(service)

        # Validate through the same _client() closure every subsequent tool
        # call actually uses -- not a separate base-session check -- so an
        # assume-role connection gets the assumed identity validated, not
        # just the underlying profile's. A get_caller_identity failure here
        # means every other AWS call on this connection will fail too (it
        # requires no permissions beyond a valid, non-expired identity), so
        # this must raise rather than silently proceed with a broken
        # connection (previously swallowed here entirely, meaning the REPL
        # would show the connection as resolved and only fail confusingly
        # deep inside the model's first real tool call).
        account_id = _client("sts").get_caller_identity()["Account"]
    except ClientError as exc:
        raise ConnectionError_(exc.response["Error"]["Code"]) from exc
    except Exception as exc:
        raise ConnectionError_(str(exc)) from exc

    return ToolContext(client=_client, account_id=account_id, region=region)
