import json

import boto3
from moto import mock_aws

from agentic_core.tools.base import ToolContext
from agentic_core.tools.billing_tools import (
    BillingGetCostAndUsageInput,
    BillingGetDimensionValuesInput,
    billing_get_cost_and_usage,
    billing_get_dimension_values,
)
from agentic_core.tools.ecs_eks_tools import (
    EcsContainerDefinition,
    EcsCreateClusterInput,
    EcsCreateServiceInput,
    EcsDescribeServicesInput,
    EcsDescribeTaskDefinitionInput,
    EcsListClustersInput,
    EcsListTaskDefinitionsInput,
    EcsRegisterTaskDefinitionInput,
    EcsUpdateServiceDesiredCountInput,
    EksDescribeClusterInput,
    EksListClustersInput,
    ecs_create_cluster,
    ecs_create_service,
    ecs_describe_services,
    ecs_describe_task_definition,
    ecs_list_clusters,
    ecs_list_task_definitions,
    ecs_register_task_definition,
    ecs_update_service_desired_count,
    eks_describe_cluster,
    eks_list_clusters,
    register_ecs_eks_tools,
)
from agentic_core.tools.iam_tools import (
    IamGetRoleInput,
    IamListAttachedRolePoliciesInput,
    IamListPoliciesInput,
    IamListRolesInput,
    IamListUsersInput,
    iam_get_role,
    iam_list_attached_role_policies,
    iam_list_policies,
    iam_list_roles,
    iam_list_users,
)
from agentic_core.tools.rds_tools import (
    RdsCreateInstanceInput,
    RdsDeleteInstanceInput,
    RdsDescribeInstancesInput,
    RdsDescribeOrderableInstanceOptionsInput,
    RdsStartInstanceInput,
    RdsStopInstanceInput,
    rds_create_instance,
    rds_delete_instance,
    rds_describe_instances,
    rds_describe_orderable_instance_options,
    rds_start_instance,
    rds_stop_instance,
)
from agentic_core.tools.registry import ToolRegistry
from agentic_core.tools.rds_tools import register_rds_tools


def _make_ctx(region: str = "us-east-1") -> ToolContext:
    return ToolContext(client=lambda s: boto3.client(s, region_name=region), account_id="123", region=region)


@mock_aws
def test_rds_lifecycle():
    ctx = _make_ctx()
    rds = ctx.client("rds")
    rds.create_db_instance(
        DBInstanceIdentifier="mydb",
        DBInstanceClass="db.t3.micro",
        Engine="mysql",
        MasterUsername="admin",
        MasterUserPassword="password123",
        AllocatedStorage=20,
    )

    described = rds_describe_instances(ctx, RdsDescribeInstancesInput())
    assert described.success
    assert described.output["instances"][0]["id"] == "mydb"

    assert rds_stop_instance(ctx, RdsStopInstanceInput(db_instance_identifier="mydb")).success
    assert rds_start_instance(ctx, RdsStartInstanceInput(db_instance_identifier="mydb")).success


@mock_aws
def test_rds_create_instance_generates_password_and_is_discoverable():
    ctx = _make_ctx()
    created = rds_create_instance(
        ctx, RdsCreateInstanceInput(db_instance_identifier="new-db", engine="postgres", master_username="dbadmin")
    )
    assert created.success
    assert created.output["db_instance_identifier"] == "new-db"
    assert created.output["master_username"] == "dbadmin"
    # A real, non-empty password was generated -- never left blank or a
    # caller-supplied/predictable value.
    assert len(created.output["master_user_password"]) >= 20

    described = rds_describe_instances(ctx, RdsDescribeInstancesInput(db_instance_identifier="new-db"))
    assert described.success
    assert described.output["instances"][0]["id"] == "new-db"


def test_rds_create_instance_public_exposure_is_hardened_tier():
    registry = ToolRegistry()
    register_rds_tools(registry)
    spec = registry.get("rds_create_instance")

    private_params = RdsCreateInstanceInput(db_instance_identifier="db", engine="postgres")
    public_params = RdsCreateInstanceInput(db_instance_identifier="db", engine="postgres", publicly_accessible=True)

    assert spec.always_approvable(private_params) is True
    assert spec.always_approvable(public_params) is False


@mock_aws
def test_rds_delete_instance_auto_names_final_snapshot():
    ctx = _make_ctx()
    rds_create_instance(ctx, RdsCreateInstanceInput(db_instance_identifier="to-delete", engine="postgres"))

    result = rds_delete_instance(ctx, RdsDeleteInstanceInput(db_instance_identifier="to-delete"))
    assert result.success
    assert result.output["final_db_snapshot_identifier"].startswith("to-delete-final-")

    snapshots = ctx.client("rds").describe_db_snapshots(DBInstanceIdentifier="to-delete")["DBSnapshots"]
    assert any(s["DBSnapshotIdentifier"] == result.output["final_db_snapshot_identifier"] for s in snapshots)


@mock_aws
def test_rds_delete_instance_can_skip_final_snapshot():
    ctx = _make_ctx()
    rds_create_instance(ctx, RdsCreateInstanceInput(db_instance_identifier="throwaway", engine="postgres"))

    result = rds_delete_instance(
        ctx, RdsDeleteInstanceInput(db_instance_identifier="throwaway", skip_final_snapshot=True)
    )
    assert result.success
    assert result.output["final_db_snapshot_identifier"] is None


def test_rds_delete_instance_is_hardened_tier():
    registry = ToolRegistry()
    register_rds_tools(registry)
    assert registry.get("rds_delete_instance").always_approvable is False


@mock_aws
def test_rds_describe_orderable_instance_options_structurally_succeeds():
    # moto returns no orderable-option fixture data for postgres (a coverage
    # gap, not exercised here -- same class of gap as billing_get_cost_and_usage
    # above), but this confirms the call shape/parsing is correct end-to-end.
    ctx = _make_ctx()
    result = rds_describe_orderable_instance_options(
        ctx, RdsDescribeOrderableInstanceOptionsInput(engine="postgres")
    )
    assert result.success
    assert result.output["orderable_options"] == []


@mock_aws
def test_iam_read_only_tools():
    ctx = _make_ctx()
    iam = ctx.client("iam")
    iam.create_user(UserName="alice")
    iam.create_role(RoleName="my-role", AssumeRolePolicyDocument="{}")
    policy_doc = json.dumps(
        {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "s3:GetObject", "Resource": "*"}]}
    )
    policy_arn = iam.create_policy(PolicyName="my-policy", PolicyDocument=policy_doc)["Policy"]["Arn"]
    iam.attach_role_policy(RoleName="my-role", PolicyArn=policy_arn)

    assert "alice" in {u["name"] for u in iam_list_users(ctx, IamListUsersInput()).output["users"]}
    assert "my-role" in {r["name"] for r in iam_list_roles(ctx, IamListRolesInput()).output["roles"]}
    policies = iam_list_attached_role_policies(ctx, IamListAttachedRolePoliciesInput(role_name="my-role"))
    assert policies.success
    assert policies.output["policies"][0]["name"] == "my-policy"

    role = iam_get_role(ctx, IamGetRoleInput(role_name="my-role"))
    assert role.success
    assert role.output["name"] == "my-role"
    assert role.output["assume_role_policy_document"] is not None

    listed_policies = iam_list_policies(ctx, IamListPoliciesInput())
    assert "my-policy" in {p["name"] for p in listed_policies.output["policies"]}


@mock_aws
def test_ecs_eks_tools():
    ctx = _make_ctx()

    created_cluster = ecs_create_cluster(ctx, EcsCreateClusterInput(cluster_name="my-cluster"))
    assert created_cluster.success

    registered = ecs_register_task_definition(
        ctx,
        EcsRegisterTaskDefinitionInput(
            family="my-task",
            containers=[EcsContainerDefinition(name="app", image="nginx", memory=128, port_mappings=[80])],
            requires_fargate=True,
            cpu="256",
            memory="512",
        ),
    )
    assert registered.success
    assert registered.output["revision"] == 1

    listed_defs = ecs_list_task_definitions(ctx, EcsListTaskDefinitionsInput(family_prefix="my-task"))
    assert any("my-task" in arn for arn in listed_defs.output["task_definition_arns"])

    described_def = ecs_describe_task_definition(ctx, EcsDescribeTaskDefinitionInput(task_definition="my-task"))
    assert described_def.success
    assert described_def.output["containers"][0]["image"] == "nginx"

    subnet_id = ctx.client("ec2").describe_subnets()["Subnets"][0]["SubnetId"]
    created_service = ecs_create_service(
        ctx,
        EcsCreateServiceInput(
            cluster="my-cluster",
            service_name="my-service",
            task_definition="my-task",
            desired_count=1,
            subnet_ids=[subnet_id],
        ),
    )
    assert created_service.success

    clusters = ecs_list_clusters(ctx, EcsListClustersInput())
    assert any("my-cluster" in arn for arn in clusters.output["cluster_arns"])

    services = ecs_describe_services(ctx, EcsDescribeServicesInput(cluster="my-cluster", service_names=["my-service"]))
    assert services.output["services"][0]["name"] == "my-service"

    scaled = ecs_update_service_desired_count(
        ctx, EcsUpdateServiceDesiredCountInput(cluster="my-cluster", service="my-service", desired_count=3)
    )
    assert scaled.success
    assert scaled.output["desired_count"] == 3

    eks = ctx.client("eks")
    eks.create_cluster(name="my-eks", roleArn="arn:aws:iam::123456789012:role/eks-role", resourcesVpcConfig={"subnetIds": ["subnet-1"]})
    assert "my-eks" in eks_list_clusters(ctx, EksListClustersInput()).output["clusters"]
    described = eks_describe_cluster(ctx, EksDescribeClusterInput(name="my-eks"))
    assert described.output["name"] == "my-eks"


def test_ecs_create_service_public_exposure_is_hardened_tier():
    registry = ToolRegistry()
    register_ecs_eks_tools(registry)
    spec = registry.get("ecs_create_service")

    private = EcsCreateServiceInput(cluster="c", service_name="s", task_definition="t")
    public = EcsCreateServiceInput(cluster="c", service_name="s", task_definition="t", assign_public_ip=True)

    assert spec.always_approvable(private) is True
    assert spec.always_approvable(public) is False


@mock_aws
def test_billing_get_cost_and_usage_structurally_succeeds():
    # moto returns no cost data for a fresh mock account, but this confirms
    # the call shape/parsing is correct end-to-end (no ClientError, correct
    # output schema) -- get_cost_forecast isn't implemented by moto at all
    # (a moto coverage gap, not exercised here).
    ctx = _make_ctx()
    result = billing_get_cost_and_usage(
        ctx, BillingGetCostAndUsageInput(start_date="2026-07-01", end_date="2026-08-01")
    )
    assert result.success
    assert result.output["periods"] == []


@mock_aws
def test_billing_get_cost_and_usage_with_group_by_and_filter():
    # Confirms the call shape/parsing for both GroupBy and Filter is correct
    # end-to-end -- moto returns no grouped cost data for a fresh mock
    # account (same coverage-gap pattern as the ungrouped case above).
    ctx = _make_ctx()
    grouped = billing_get_cost_and_usage(
        ctx,
        BillingGetCostAndUsageInput(start_date="2026-07-01", end_date="2026-08-01", group_by_dimension="SERVICE"),
    )
    assert grouped.success

    filtered = billing_get_cost_and_usage(
        ctx,
        BillingGetCostAndUsageInput(
            start_date="2026-07-01",
            end_date="2026-08-01",
            filter_dimension="SERVICE",
            filter_values=["Amazon Elastic Compute Cloud - Compute"],
        ),
    )
    assert filtered.success


@mock_aws
def test_billing_get_dimension_values_hits_documented_moto_gap():
    # get_dimension_values raises a plain NotImplementedError in moto (not a
    # real-AWS-shaped ClientError, so the handler's `except ClientError`
    # doesn't catch it here -- only the agent loop's outer exception guard
    # would, same as rds_describe_engine_versions). This documents that it's
    # moto's own limitation, not a bug in the tool's request construction --
    # if moto ever adds support, this test starts failing and should be
    # replaced with a real assertion on the tool's output.
    ctx = _make_ctx()
    try:
        billing_get_dimension_values(
            ctx, BillingGetDimensionValuesInput(dimension="SERVICE", start_date="2026-07-01", end_date="2026-08-01")
        )
        raised = False
    except NotImplementedError:
        raised = True
    assert raised
