"""ECS/EKS cluster-level AWS API management only -- in-cluster Kubernetes API
actions (kubectl-style pod/deployment management) are explicitly out of
scope (plan §3's ECSEKSManagementPolicy note) and have no tool here.
"""
from botocore.exceptions import ClientError
from pydantic import BaseModel

from agentic_core.tools.base import ToolContext, ToolResult, ToolSpec


class EcsListClustersInput(BaseModel):
    pass


class EcsCreateClusterInput(BaseModel):
    cluster_name: str


class EcsContainerDefinition(BaseModel):
    name: str
    image: str
    memory: int | None = None  # MiB, hard limit -- required unless set at the task level (Fargate)
    cpu: int | None = None
    port_mappings: list[int] = []  # container ports to expose
    environment: dict[str, str] = {}
    essential: bool = True


class EcsRegisterTaskDefinitionInput(BaseModel):
    family: str
    containers: list[EcsContainerDefinition]
    execution_role_arn: str | None = None  # required for Fargate (pulls the image, writes logs)
    task_role_arn: str | None = None  # the app's own AWS permissions, if it calls other AWS services
    requires_fargate: bool = True
    cpu: str | None = None  # task-level, required for Fargate, e.g. "256"
    memory: str | None = None  # task-level, required for Fargate, e.g. "512"


class EcsListTaskDefinitionsInput(BaseModel):
    family_prefix: str | None = None


class EcsDescribeTaskDefinitionInput(BaseModel):
    task_definition: str  # family, family:revision, or full ARN


class EcsCreateServiceInput(BaseModel):
    cluster: str
    service_name: str
    task_definition: str
    desired_count: int = 1
    launch_type: str = "FARGATE"
    subnet_ids: list[str] = []  # required for FARGATE (awsvpc networking)
    security_group_ids: list[str] = []
    assign_public_ip: bool = False


class EcsDescribeServicesInput(BaseModel):
    cluster: str
    service_names: list[str]


class EcsUpdateServiceDesiredCountInput(BaseModel):
    cluster: str
    service: str
    desired_count: int


class EksListClustersInput(BaseModel):
    pass


class EksDescribeClusterInput(BaseModel):
    name: str


def ecs_list_clusters(ctx: ToolContext, params: EcsListClustersInput) -> ToolResult:
    ecs = ctx.client("ecs")
    try:
        response = ecs.list_clusters()
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"cluster_arns": response["clusterArns"]})


def ecs_create_cluster(ctx: ToolContext, params: EcsCreateClusterInput) -> ToolResult:
    ecs = ctx.client("ecs")
    try:
        response = ecs.create_cluster(clusterName=params.cluster_name)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"cluster_arn": response["cluster"]["clusterArn"]})


def ecs_register_task_definition(ctx: ToolContext, params: EcsRegisterTaskDefinitionInput) -> ToolResult:
    ecs = ctx.client("ecs")
    container_defs = []
    for c in params.containers:
        cd: dict = {"name": c.name, "image": c.image, "essential": c.essential}
        if c.memory:
            cd["memory"] = c.memory
        if c.cpu:
            cd["cpu"] = c.cpu
        if c.port_mappings:
            cd["portMappings"] = [{"containerPort": p} for p in c.port_mappings]
        if c.environment:
            cd["environment"] = [{"name": k, "value": v} for k, v in c.environment.items()]
        container_defs.append(cd)

    kwargs: dict = {"family": params.family, "containerDefinitions": container_defs}
    if params.execution_role_arn:
        kwargs["executionRoleArn"] = params.execution_role_arn
    if params.task_role_arn:
        kwargs["taskRoleArn"] = params.task_role_arn
    if params.requires_fargate:
        kwargs["requiresCompatibilities"] = ["FARGATE"]
        kwargs["networkMode"] = "awsvpc"
        if params.cpu:
            kwargs["cpu"] = params.cpu
        if params.memory:
            kwargs["memory"] = params.memory

    try:
        response = ecs.register_task_definition(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    td = response["taskDefinition"]
    return ToolResult(
        success=True,
        output={"task_definition_arn": td["taskDefinitionArn"], "family": td["family"], "revision": td["revision"]},
    )


def ecs_list_task_definitions(ctx: ToolContext, params: EcsListTaskDefinitionsInput) -> ToolResult:
    ecs = ctx.client("ecs")
    kwargs = {"familyPrefix": params.family_prefix} if params.family_prefix else {}
    try:
        response = ecs.list_task_definitions(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"task_definition_arns": response["taskDefinitionArns"]})


def ecs_describe_task_definition(ctx: ToolContext, params: EcsDescribeTaskDefinitionInput) -> ToolResult:
    ecs = ctx.client("ecs")
    try:
        response = ecs.describe_task_definition(taskDefinition=params.task_definition)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    td = response["taskDefinition"]
    return ToolResult(
        success=True,
        output={
            "family": td["family"],
            "revision": td["revision"],
            "status": td.get("status"),
            "containers": [{"name": c["name"], "image": c["image"]} for c in td.get("containerDefinitions", [])],
        },
    )


def ecs_create_service(ctx: ToolContext, params: EcsCreateServiceInput) -> ToolResult:
    """assign_public_ip=True is the generalized public-exposure trigger here
    (plan §15) -- same reasoning as rds_create_instance's publicly_accessible
    flag -- so it's gated hardened tier via _ecs_service_is_public below."""
    ecs = ctx.client("ecs")
    kwargs: dict = {
        "cluster": params.cluster,
        "serviceName": params.service_name,
        "taskDefinition": params.task_definition,
        "desiredCount": params.desired_count,
        "launchType": params.launch_type,
    }
    if params.launch_type == "FARGATE" or params.subnet_ids:
        kwargs["networkConfiguration"] = {
            "awsvpcConfiguration": {
                "subnets": params.subnet_ids,
                "securityGroups": params.security_group_ids,
                "assignPublicIp": "ENABLED" if params.assign_public_ip else "DISABLED",
            }
        }
    try:
        response = ecs.create_service(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(
        success=True,
        output={"service_arn": response["service"]["serviceArn"], "status": response["service"].get("status")},
    )


def ecs_describe_services(ctx: ToolContext, params: EcsDescribeServicesInput) -> ToolResult:
    ecs = ctx.client("ecs")
    try:
        response = ecs.describe_services(cluster=params.cluster, services=params.service_names)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    services = [
        {
            "name": s["serviceName"],
            "status": s.get("status"),
            "desired_count": s.get("desiredCount"),
            "running_count": s.get("runningCount"),
        }
        for s in response["services"]
    ]
    return ToolResult(success=True, output={"services": services})


def ecs_update_service_desired_count(ctx: ToolContext, params: EcsUpdateServiceDesiredCountInput) -> ToolResult:
    ecs = ctx.client("ecs")
    try:
        response = ecs.update_service(
            cluster=params.cluster, service=params.service, desiredCount=params.desired_count
        )
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(
        success=True,
        output={"service": params.service, "desired_count": response["service"].get("desiredCount")},
    )


def _ecs_service_is_public(params: EcsCreateServiceInput) -> bool:
    return params.assign_public_ip


def eks_list_clusters(ctx: ToolContext, params: EksListClustersInput) -> ToolResult:
    eks = ctx.client("eks")
    try:
        response = eks.list_clusters()
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"clusters": response["clusters"]})


def eks_describe_cluster(ctx: ToolContext, params: EksDescribeClusterInput) -> ToolResult:
    eks = ctx.client("eks")
    try:
        response = eks.describe_cluster(name=params.name)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    cluster = response["cluster"]
    return ToolResult(
        success=True,
        output={
            "name": cluster["name"],
            "status": cluster.get("status"),
            "version": cluster.get("version"),
            "endpoint": cluster.get("endpoint"),
        },
    )


def register_ecs_eks_tools(registry) -> None:
    registry.register(
        ToolSpec(
            name="ecs_list_clusters",
            description="List ECS cluster ARNs in the connected account/region.",
            input_model=EcsListClustersInput,
            handler=ecs_list_clusters,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="ecs_create_cluster",
            description="Create a new, empty ECS cluster -- the logical grouping services/tasks run in. Does "
            "not provision any compute by itself (Fargate is serverless; an EC2-backed cluster needs "
            "instances registered separately, out of scope here).",
            input_model=EcsCreateClusterInput,
            handler=ecs_create_cluster,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="ecs_register_task_definition",
            description="Register a new ECS task definition (container image(s), CPU/memory, port mappings, "
            "env vars) -- the blueprint ecs_create_service actually runs. Defaults to requires_fargate=True "
            "(serverless, no EC2 instances to manage).",
            input_model=EcsRegisterTaskDefinitionInput,
            handler=ecs_register_task_definition,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="ecs_list_task_definitions",
            description="List registered task definition ARNs, optionally filtered by family name prefix.",
            input_model=EcsListTaskDefinitionsInput,
            handler=ecs_list_task_definitions,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="ecs_describe_task_definition",
            description="Get the container definitions (image, ports, env vars) for a registered task definition.",
            input_model=EcsDescribeTaskDefinitionInput,
            handler=ecs_describe_task_definition,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="ecs_create_service",
            description="Create a new ECS service that keeps desired_count copies of a task definition running "
            "(with FARGATE, requires subnet_ids -- use ec2_describe_subnets first). assign_public_ip=True makes "
            "the tasks reachable from the public internet if the security group also allows it, and requires "
            "explicit confirmation every time regardless of prior approvals; False (the default) stays ordinary "
            "tier.",
            input_model=EcsCreateServiceInput,
            handler=ecs_create_service,
            requires_approval=True,
            always_approvable=lambda params: not _ecs_service_is_public(params),
        )
    )
    registry.register(
        ToolSpec(
            name="ecs_describe_services",
            description="Get status/desired-vs-running counts for one or more ECS services in a cluster.",
            input_model=EcsDescribeServicesInput,
            handler=ecs_describe_services,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="ecs_update_service_desired_count",
            description="Scale an ECS service up or down by changing its desired task count.",
            input_model=EcsUpdateServiceDesiredCountInput,
            handler=ecs_update_service_desired_count,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="eks_list_clusters",
            description="List EKS cluster names in the connected account/region.",
            input_model=EksListClustersInput,
            handler=eks_list_clusters,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="eks_describe_cluster",
            description="Get details (status, Kubernetes version, API endpoint) for an EKS cluster.",
            input_model=EksDescribeClusterInput,
            handler=eks_describe_cluster,
            requires_approval=False,
        )
    )
