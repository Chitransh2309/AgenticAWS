import secrets
from datetime import datetime, timezone

from botocore.exceptions import ClientError
from pydantic import BaseModel

from agentic_core.tools.base import ToolContext, ToolResult, ToolSpec


class RdsDescribeInstancesInput(BaseModel):
    db_instance_identifier: str | None = None


class RdsDescribeEngineVersionsInput(BaseModel):
    engine: str  # e.g. "postgres", "mysql", "mariadb"
    default_only: bool = True


class RdsDescribeOrderableInstanceOptionsInput(BaseModel):
    engine: str
    engine_version: str | None = None


class RdsCreateInstanceInput(BaseModel):
    db_instance_identifier: str
    engine: str  # e.g. "postgres", "mysql", "mariadb"
    db_instance_class: str = "db.t3.micro"
    allocated_storage: int = 20
    master_username: str = "admin"
    db_name: str | None = None
    engine_version: str | None = None
    vpc_security_group_ids: list[str] = []
    publicly_accessible: bool = False


class RdsStartInstanceInput(BaseModel):
    db_instance_identifier: str


class RdsStopInstanceInput(BaseModel):
    db_instance_identifier: str


class RdsDeleteInstanceInput(BaseModel):
    db_instance_identifier: str
    skip_final_snapshot: bool = False
    final_db_snapshot_identifier: str | None = None


def rds_describe_instances(ctx: ToolContext, params: RdsDescribeInstancesInput) -> ToolResult:
    rds = ctx.client("rds")
    try:
        kwargs = {"DBInstanceIdentifier": params.db_instance_identifier} if params.db_instance_identifier else {}
        response = rds.describe_db_instances(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    instances = [
        {
            "id": i["DBInstanceIdentifier"],
            "engine": i.get("Engine"),
            "status": i.get("DBInstanceStatus"),
            "instance_class": i.get("DBInstanceClass"),
            "endpoint": i.get("Endpoint", {}).get("Address"),
        }
        for i in response["DBInstances"]
    ]
    return ToolResult(success=True, output={"instances": instances})


def rds_describe_engine_versions(ctx: ToolContext, params: RdsDescribeEngineVersionsInput) -> ToolResult:
    """Valid engine_version strings vary by engine/region and change as AWS
    deprecates old minor versions -- a model guessing one from training data
    (e.g. "13.7") can easily pick a version no longer offered. Always call
    this first and pick an exact version from the result.

    Note for test authors: moto raises a plain NotImplementedError (not a
    botocore ClientError) for this specific action -- a moto coverage gap,
    not something that happens against real AWS -- so this one isn't
    exercised against moto in this suite, same as eb_create_environment.
    """
    rds = ctx.client("rds")
    try:
        response = rds.describe_db_engine_versions(Engine=params.engine, DefaultOnly=params.default_only)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    versions = [
        {"engine": v["Engine"], "engine_version": v["EngineVersion"], "description": v.get("DBEngineVersionDescription")}
        for v in response["DBEngineVersions"]
    ]
    return ToolResult(success=True, output={"engine_versions": versions})


def rds_describe_orderable_instance_options(
    ctx: ToolContext, params: RdsDescribeOrderableInstanceOptionsInput
) -> ToolResult:
    """Not every db_instance_class is offered for every engine/version/region
    combination -- this confirms a class is actually orderable before
    rds_create_instance tries it, instead of guessing and failing."""
    rds = ctx.client("rds")
    kwargs = {"Engine": params.engine}
    if params.engine_version:
        kwargs["EngineVersion"] = params.engine_version
    try:
        response = rds.describe_orderable_db_instance_options(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    seen = set()
    options = []
    for opt in response["OrderableDBInstanceOptions"]:
        key = (opt["DBInstanceClass"], opt.get("EngineVersion"))
        if key in seen:
            continue
        seen.add(key)
        options.append(
            {
                "db_instance_class": opt["DBInstanceClass"],
                "engine_version": opt.get("EngineVersion"),
                "storage_type": opt.get("StorageType"),
            }
        )
    return ToolResult(success=True, output={"orderable_options": options})


def rds_create_instance(ctx: ToolContext, params: RdsCreateInstanceInput) -> ToolResult:
    """Generates the master password itself rather than accepting one as a
    parameter -- an LLM-supplied or LLM-invented password would be weak/
    predictable, and either way every tool argument and result flows through
    the conversation and audit log by architectural necessity, so there's no
    version of this that avoids exposing *some* credential there. Returning a
    strong random one and saying so plainly is the honest option, not
    pretending a caller-supplied password would be any more private."""
    rds = ctx.client("rds")
    master_password = secrets.token_urlsafe(24)
    kwargs = {
        "DBInstanceIdentifier": params.db_instance_identifier,
        "DBInstanceClass": params.db_instance_class,
        "Engine": params.engine,
        "AllocatedStorage": params.allocated_storage,
        "MasterUsername": params.master_username,
        "MasterUserPassword": master_password,
        "PubliclyAccessible": params.publicly_accessible,
    }
    if params.db_name:
        kwargs["DBName"] = params.db_name
    if params.engine_version:
        kwargs["EngineVersion"] = params.engine_version
    if params.vpc_security_group_ids:
        kwargs["VpcSecurityGroupIds"] = params.vpc_security_group_ids

    try:
        response = rds.create_db_instance(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])

    instance = response["DBInstance"]
    return ToolResult(
        success=True,
        output={
            "db_instance_identifier": instance["DBInstanceIdentifier"],
            "status": instance.get("DBInstanceStatus"),
            "master_username": params.master_username,
            "master_user_password": master_password,
            "publicly_accessible": instance.get("PubliclyAccessible", params.publicly_accessible),
            "note": "This master password has necessarily passed through chat/audit history to reach you -- "
            "treat it as already exposed. Rotate it (aws rds modify-db-instance --master-user-password <new> "
            "--apply-immediately) before using this database for anything beyond a sandbox.",
        },
    )


def rds_start_instance(ctx: ToolContext, params: RdsStartInstanceInput) -> ToolResult:
    rds = ctx.client("rds")
    try:
        response = rds.start_db_instance(DBInstanceIdentifier=params.db_instance_identifier)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(
        success=True,
        output={"id": params.db_instance_identifier, "status": response["DBInstance"].get("DBInstanceStatus")},
    )


def rds_stop_instance(ctx: ToolContext, params: RdsStopInstanceInput) -> ToolResult:
    rds = ctx.client("rds")
    try:
        response = rds.stop_db_instance(DBInstanceIdentifier=params.db_instance_identifier)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(
        success=True,
        output={"id": params.db_instance_identifier, "status": response["DBInstance"].get("DBInstanceStatus")},
    )


def rds_delete_instance(ctx: ToolContext, params: RdsDeleteInstanceInput) -> ToolResult:
    """PERMANENTLY destroys the instance and, unless skip_final_snapshot is
    True, all of its data except for one last snapshot -- defaults to taking
    that snapshot (data-loss-by-default is the wrong default), auto-naming it
    if the caller didn't, since AWS itself just rejects the call outright if
    neither skip_final_snapshot nor a name is given."""
    rds = ctx.client("rds")
    kwargs = {"DBInstanceIdentifier": params.db_instance_identifier, "SkipFinalSnapshot": params.skip_final_snapshot}
    if not params.skip_final_snapshot:
        snapshot_id = params.final_db_snapshot_identifier or (
            f"{params.db_instance_identifier}-final-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        )
        kwargs["FinalDBSnapshotIdentifier"] = snapshot_id

    try:
        response = rds.delete_db_instance(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])

    return ToolResult(
        success=True,
        output={
            "db_instance_identifier": params.db_instance_identifier,
            "status": response["DBInstance"].get("DBInstanceStatus"),
            "final_db_snapshot_identifier": kwargs.get("FinalDBSnapshotIdentifier"),
        },
    )


def _rds_is_public(params: RdsCreateInstanceInput) -> bool:
    # Generalized public-exposure rule (plan §11.4.2, §15): a database
    # reachable from the public internet is hardened tier regardless of AWS
    # service, same as ec2_authorize_security_group_ingress(0.0.0.0/0),
    # s3_enable_static_hosting, and eb_create_environment. Private (the
    # default) stays ordinary tier.
    return params.publicly_accessible


def register_rds_tools(registry) -> None:
    registry.register(
        ToolSpec(
            name="rds_describe_instances",
            description="List RDS database instances in the connected account/region, optionally filtered by identifier.",
            input_model=RdsDescribeInstancesInput,
            handler=rds_describe_instances,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="rds_describe_engine_versions",
            description="Find valid engine_version strings for rds_create_instance. ALWAYS call this before "
            "rds_create_instance if you're passing engine_version explicitly -- never guess or recall one, "
            "valid versions vary by engine/region and change as AWS deprecates old ones.",
            input_model=RdsDescribeEngineVersionsInput,
            handler=rds_describe_engine_versions,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="rds_describe_orderable_instance_options",
            description="Find which db_instance_class values are actually offered for a given engine/version in "
            "this region. Use this if unsure whether a class like 'db.t3.micro' is available before "
            "rds_create_instance tries it.",
            input_model=RdsDescribeOrderableInstanceOptionsInput,
            handler=rds_describe_orderable_instance_options,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="rds_create_instance",
            description="Provision a new RDS database instance. Generates and returns a strong random master "
            "password in the result -- there is no way to avoid it appearing in chat/audit history in this "
            "architecture, so tell the user to treat it as already exposed and rotate it for anything beyond a "
            "sandbox. publicly_accessible defaults to False (VPC-internal only); setting it True makes the "
            "database reachable from the public internet and requires fresh confirmation every time regardless "
            "of prior approvals. If passing engine_version explicitly, get it from "
            "rds_describe_engine_versions first -- don't guess.",
            input_model=RdsCreateInstanceInput,
            handler=rds_create_instance,
            requires_approval=True,
            always_approvable=lambda params: not _rds_is_public(params),
        )
    )
    registry.register(
        ToolSpec(
            name="rds_start_instance",
            description="Start a stopped RDS database instance.",
            input_model=RdsStartInstanceInput,
            handler=rds_start_instance,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="rds_stop_instance",
            description="Stop a running RDS database instance.",
            input_model=RdsStopInstanceInput,
            handler=rds_stop_instance,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="rds_delete_instance",
            description="PERMANENTLY delete an RDS database instance. By default takes a final snapshot first "
            "(auto-named if you don't supply final_db_snapshot_identifier) -- pass skip_final_snapshot=True only "
            "if the user explicitly says the data doesn't need to be kept. This cannot be undone.",
            input_model=RdsDeleteInstanceInput,
            handler=rds_delete_instance,
            requires_approval=True,
            always_approvable=False,
        )
    )
