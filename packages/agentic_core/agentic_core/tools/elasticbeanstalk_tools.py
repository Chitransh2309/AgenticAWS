"""Elastic Beanstalk (plan §11.4.3): AWS's managed PaaS, preferred over the
raw EC2 + user_data path (§11.4.2) when the project fits a supported
platform -- EB's platform runtime handles process supervision itself, which
closes most of the resiliency gap the EC2 path admittedly has.
"""
import io
import uuid
import zipfile
from pathlib import Path

from botocore.exceptions import ClientError
from pydantic import BaseModel

from agentic_core.tools.base import ToolContext, ToolResult, ToolSpec


class EbListAvailableSolutionStacksInput(BaseModel):
    name_filter: str | None = None  # e.g. "Node.js" -- substring match, case-insensitive


class EbCreateApplicationInput(BaseModel):
    name: str
    description: str = ""


class EbDeployFromDirectoryInput(BaseModel):
    application_name: str
    version_label: str
    directory: str


class EbCreateEnvironmentInput(BaseModel):
    application_name: str
    environment_name: str
    version_label: str
    platform: str  # EB solution stack name, e.g. "64bit Amazon Linux 2023 v6.1.0 running Node.js 20"
    environment_variables: dict[str, str] = {}
    option_settings: list[dict] = []


class EbSetEnvironmentVariablesInput(BaseModel):
    environment_name: str
    environment_variables: dict[str, str]


def _env_vars_to_option_settings(environment_variables: dict[str, str]) -> list[dict]:
    return [
        {"Namespace": "aws:elasticbeanstalk:application:environment", "OptionName": key, "Value": value}
        for key, value in environment_variables.items()
    ]


class EbDeployVersionInput(BaseModel):
    environment_name: str
    version_label: str


class EbDescribeEnvironmentsInput(BaseModel):
    application_name: str | None = None
    environment_names: list[str] | None = None


class EbDescribeEventsInput(BaseModel):
    environment_name: str
    max_records: int = 20


class EbTerminateEnvironmentInput(BaseModel):
    environment_name: str


class EbDeleteApplicationInput(BaseModel):
    application_name: str
    terminate_env_by_force: bool = False


def _zip_directory(directory: str) -> bytes:
    root = Path(directory)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in root.rglob("*"):
            if file_path.is_file():
                zf.write(file_path, file_path.relative_to(root))
    return buffer.getvalue()


def eb_list_available_solution_stacks(ctx: ToolContext, params: EbListAvailableSolutionStacksInput) -> ToolResult:
    """AWS renames/retires these strings as it ships new platform versions --
    a model guessing one from training data (e.g. "Node.js 18") will almost
    always get a stale or wrong name. Always call this first and pick an
    exact string from the result rather than constructing one."""
    eb = ctx.client("elasticbeanstalk")
    try:
        response = eb.list_available_solution_stacks()
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    stacks = response.get("SolutionStacks", [])
    if params.name_filter:
        needle = params.name_filter.lower()
        stacks = [s for s in stacks if needle in s.lower()]
    return ToolResult(success=True, output={"solution_stacks": stacks})


def eb_create_application(ctx: ToolContext, params: EbCreateApplicationInput) -> ToolResult:
    eb = ctx.client("elasticbeanstalk")
    try:
        kwargs = {"ApplicationName": params.name}
        if params.description:
            kwargs["Description"] = params.description
        eb.create_application(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"application_name": params.name})


def eb_deploy_from_directory(ctx: ToolContext, params: EbDeployFromDirectoryInput) -> ToolResult:
    root = Path(params.directory)
    if not root.is_dir():
        return ToolResult(success=False, error=f"No such local directory: {params.directory}")
    zip_bytes = _zip_directory(params.directory)

    eb = ctx.client("elasticbeanstalk")
    s3 = ctx.client("s3")
    try:
        location = eb.create_storage_location()
        bucket = location["S3Bucket"]
        key = f"{params.application_name}/{params.version_label}-{uuid.uuid4().hex[:8]}.zip"
        s3.put_object(Bucket=bucket, Key=key, Body=zip_bytes)
        eb.create_application_version(
            ApplicationName=params.application_name,
            VersionLabel=params.version_label,
            SourceBundle={"S3Bucket": bucket, "S3Key": key},
        )
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])

    return ToolResult(
        success=True,
        output={"application_name": params.application_name, "version_label": params.version_label, "s3_key": key},
    )


def eb_create_environment(ctx: ToolContext, params: EbCreateEnvironmentInput) -> ToolResult:
    """Provisions a real, internet-facing EC2 + load balancer + auto scaling
    environment by default -- hardened tier (plan §11.4.3, §15), the same
    generalized public-exposure rule as s3_enable_static_hosting and
    ec2_authorize_security_group_ingress(0.0.0.0/0)."""
    eb = ctx.client("elasticbeanstalk")
    option_settings = [*params.option_settings, *_env_vars_to_option_settings(params.environment_variables)]
    try:
        response = eb.create_environment(
            ApplicationName=params.application_name,
            EnvironmentName=params.environment_name,
            VersionLabel=params.version_label,
            SolutionStackName=params.platform,
            OptionSettings=option_settings,
        )
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(
        success=True,
        output={
            "environment_name": params.environment_name,
            "environment_id": response.get("EnvironmentId"),
            "status": response.get("Status"),
        },
    )


def eb_set_environment_variables(ctx: ToolContext, params: EbSetEnvironmentVariablesInput) -> ToolResult:
    """Updates env vars on an *existing* environment (e.g. pointing a backend
    at the frontend's URL once it's known) without recreating it -- ordinary
    tier, since it doesn't change the environment's public-exposure status,
    matching eb_deploy_version."""
    eb = ctx.client("elasticbeanstalk")
    try:
        response = eb.update_environment(
            EnvironmentName=params.environment_name,
            OptionSettings=_env_vars_to_option_settings(params.environment_variables),
        )
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(
        success=True, output={"environment_name": params.environment_name, "status": response.get("Status")}
    )


def eb_deploy_version(ctx: ToolContext, params: EbDeployVersionInput) -> ToolResult:
    eb = ctx.client("elasticbeanstalk")
    try:
        response = eb.update_environment(EnvironmentName=params.environment_name, VersionLabel=params.version_label)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(
        success=True, output={"environment_name": params.environment_name, "status": response.get("Status")}
    )


def eb_describe_environments(ctx: ToolContext, params: EbDescribeEnvironmentsInput) -> ToolResult:
    eb = ctx.client("elasticbeanstalk")
    kwargs = {}
    if params.application_name:
        kwargs["ApplicationName"] = params.application_name
    if params.environment_names:
        kwargs["EnvironmentNames"] = params.environment_names
    try:
        response = eb.describe_environments(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    environments = [
        {
            "name": e["EnvironmentName"],
            "status": e.get("Status"),
            "health": e.get("Health"),
            "cname": e.get("CNAME"),
            "version_label": e.get("VersionLabel"),
        }
        for e in response["Environments"]
    ]
    return ToolResult(success=True, output={"environments": environments})


def eb_describe_events(ctx: ToolContext, params: EbDescribeEventsInput) -> ToolResult:
    eb = ctx.client("elasticbeanstalk")
    try:
        response = eb.describe_events(EnvironmentName=params.environment_name, MaxRecords=params.max_records)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    events = [
        {"message": e["Message"], "severity": e.get("Severity"), "date": e["EventDate"].isoformat()}
        for e in response["Events"]
    ]
    return ToolResult(success=True, output={"events": events})


def eb_terminate_environment(ctx: ToolContext, params: EbTerminateEnvironmentInput) -> ToolResult:
    eb = ctx.client("elasticbeanstalk")
    try:
        response = eb.terminate_environment(EnvironmentName=params.environment_name)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(
        success=True, output={"environment_name": params.environment_name, "status": response.get("Status")}
    )


def eb_delete_application(ctx: ToolContext, params: EbDeleteApplicationInput) -> ToolResult:
    eb = ctx.client("elasticbeanstalk")
    try:
        eb.delete_application(
            ApplicationName=params.application_name, TerminateEnvByForce=params.terminate_env_by_force
        )
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"application_name": params.application_name})


def register_elasticbeanstalk_tools(registry) -> None:
    registry.register(
        ToolSpec(
            name="eb_list_available_solution_stacks",
            description="List the exact, currently-valid Elastic Beanstalk platform/solution-stack-name "
            "strings for this account/region (optionally filtered by a substring like 'Node.js' or 'Python'). "
            "ALWAYS call this before eb_create_environment and copy an exact string from the result -- these "
            "names change as AWS retires old platform versions, so a guessed/remembered name will usually fail.",
            input_model=EbListAvailableSolutionStacksInput,
            handler=eb_list_available_solution_stacks,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="eb_create_application",
            description="Create an Elastic Beanstalk Application -- the logical container reused across "
            "environments/versions of one project.",
            input_model=EbCreateApplicationInput,
            handler=eb_create_application,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="eb_deploy_from_directory",
            description="Zip a local directory in-memory and upload it as a new Elastic Beanstalk application "
            "version. The directory needs a package.json start script or Procfile (Node.js) or the equivalent "
            "for the target platform.",
            input_model=EbDeployFromDirectoryInput,
            handler=eb_deploy_from_directory,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="eb_create_environment",
            description="Create a new Elastic Beanstalk environment -- provisions EC2 instances, a load "
            "balancer, and auto scaling, PUBLICLY REACHABLE over the internet by default. Requires explicit "
            "confirmation every time regardless of prior approvals. `platform` MUST be an exact string from "
            "eb_list_available_solution_stacks's result -- call that first, never guess or recall one. "
            "Pass environment_variables (a flat "
            "string->string dict, e.g. {\"DATABASE_URL\": \"...\"}) to set backend config/secrets available to "
            "the app via process.env at startup -- this is the correct way to pass the app its runtime config, "
            "not fs_write (which cannot touch application source or a deployed environment).",
            input_model=EbCreateEnvironmentInput,
            handler=eb_create_environment,
            requires_approval=True,
            always_approvable=False,
        )
    )
    registry.register(
        ToolSpec(
            name="eb_set_environment_variables",
            description="Update environment variables on an ALREADY-RUNNING Elastic Beanstalk environment "
            "(e.g. once you learn the frontend's URL and need to set it as a CORS_ORIGIN/FRONTEND_URL var on "
            "the backend) without recreating the environment. Triggers an in-place app restart, not a "
            "new-environment approval -- ordinary tier.",
            input_model=EbSetEnvironmentVariablesInput,
            handler=eb_set_environment_variables,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="eb_deploy_version",
            description="Redeploy an existing (already-public) Elastic Beanstalk environment to a different "
            "application version.",
            input_model=EbDeployVersionInput,
            handler=eb_deploy_version,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="eb_describe_environments",
            description="List Elastic Beanstalk environments and their health/status/URL.",
            input_model=EbDescribeEnvironmentsInput,
            handler=eb_describe_environments,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="eb_describe_events",
            description="Get recent deployment/health events for an Elastic Beanstalk environment -- useful "
            "for diagnosing a failed deploy (e.g. platform version mismatch, missing start command).",
            input_model=EbDescribeEventsInput,
            handler=eb_describe_events,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="eb_terminate_environment",
            description="PERMANENTLY terminate an Elastic Beanstalk environment -- its EC2 instances, load "
            "balancer, and auto scaling group are all destroyed. This cannot be undone.",
            input_model=EbTerminateEnvironmentInput,
            handler=eb_terminate_environment,
            requires_approval=True,
            always_approvable=False,
        )
    )
    registry.register(
        ToolSpec(
            name="eb_delete_application",
            description="PERMANENTLY delete an Elastic Beanstalk application and, if requested, force-terminate "
            "its environments. This cannot be undone.",
            input_model=EbDeleteApplicationInput,
            handler=eb_delete_application,
            requires_approval=True,
            always_approvable=False,
        )
    )
