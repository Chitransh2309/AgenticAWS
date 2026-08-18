"""Read-only by design (plan §3's IAMReadOnlyPolicy: "list/audit only") --
granting an agent the ability to create or modify IAM roles/policies is a
privilege-escalation risk out of proportion to what this tool family is
for (letting the model answer "who can do X" / "what's this role allowed
to do"), so no mutating IAM tool exists here at all.
"""
from botocore.exceptions import ClientError
from pydantic import BaseModel

from agentic_core.tools.base import ToolContext, ToolResult, ToolSpec


class IamListUsersInput(BaseModel):
    pass


class IamListRolesInput(BaseModel):
    pass


class IamListAttachedRolePoliciesInput(BaseModel):
    role_name: str


class IamGetRoleInput(BaseModel):
    role_name: str


class IamListPoliciesInput(BaseModel):
    scope: str = "Local"  # "Local" (this account's own policies) or "AWS" (AWS-managed -- a much larger list)
    max_results: int = 50


def iam_list_users(ctx: ToolContext, params: IamListUsersInput) -> ToolResult:
    iam = ctx.client("iam")
    try:
        response = iam.list_users()
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    users = [{"name": u["UserName"], "arn": u["Arn"], "created": u["CreateDate"].isoformat()} for u in response["Users"]]
    return ToolResult(success=True, output={"users": users})


def iam_list_roles(ctx: ToolContext, params: IamListRolesInput) -> ToolResult:
    iam = ctx.client("iam")
    try:
        response = iam.list_roles()
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    roles = [{"name": r["RoleName"], "arn": r["Arn"], "created": r["CreateDate"].isoformat()} for r in response["Roles"]]
    return ToolResult(success=True, output={"roles": roles})


def iam_list_attached_role_policies(ctx: ToolContext, params: IamListAttachedRolePoliciesInput) -> ToolResult:
    iam = ctx.client("iam")
    try:
        response = iam.list_attached_role_policies(RoleName=params.role_name)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    policies = [{"name": p["PolicyName"], "arn": p["PolicyArn"]} for p in response["AttachedPolicies"]]
    return ToolResult(success=True, output={"role_name": params.role_name, "policies": policies})


def iam_get_role(ctx: ToolContext, params: IamGetRoleInput) -> ToolResult:
    """Confirms a role actually exists and shows its trust policy -- use
    before passing a role_arn to lambda_deploy_from_directory/
    ecs_register_task_definition to check it can actually be assumed by the
    intended service (e.g. lambda.amazonaws.com/ecs-tasks.amazonaws.com),
    rather than finding out from a confusing failure at that point."""
    iam = ctx.client("iam")
    try:
        response = iam.get_role(RoleName=params.role_name)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    role = response["Role"]
    return ToolResult(
        success=True,
        output={
            "name": role["RoleName"],
            "arn": role["Arn"],
            "assume_role_policy_document": role.get("AssumeRolePolicyDocument"),
            "description": role.get("Description"),
        },
    )


def iam_list_policies(ctx: ToolContext, params: IamListPoliciesInput) -> ToolResult:
    """Defaults to scope="Local" (this account's own customer-managed
    policies) since scope="AWS" returns AWS's entire managed-policy catalog
    (thousands of entries) -- capped at max_results either way."""
    iam = ctx.client("iam")
    try:
        response = iam.list_policies(Scope=params.scope, MaxItems=params.max_results)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    policies = [{"name": p["PolicyName"], "arn": p["Arn"]} for p in response["Policies"]]
    return ToolResult(success=True, output={"policies": policies})


def register_iam_tools(registry) -> None:
    registry.register(
        ToolSpec(
            name="iam_list_users",
            description="List IAM users in the connected account. Read-only.",
            input_model=IamListUsersInput,
            handler=iam_list_users,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="iam_list_roles",
            description="List IAM roles in the connected account. Read-only.",
            input_model=IamListRolesInput,
            handler=iam_list_roles,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="iam_list_attached_role_policies",
            description="List managed policies attached to an IAM role -- use to audit what a role is allowed to do. Read-only.",
            input_model=IamListAttachedRolePoliciesInput,
            handler=iam_list_attached_role_policies,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="iam_get_role",
            description="Get a single IAM role's ARN and trust policy (AssumeRolePolicyDocument). Use before "
            "passing a role_arn to lambda_deploy_from_directory/ecs_register_task_definition to confirm it "
            "exists and can actually be assumed by the intended service. Read-only.",
            input_model=IamGetRoleInput,
            handler=iam_get_role,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="iam_list_policies",
            description="List available IAM managed policies (defaults to this account's own, not AWS's much "
            "larger catalog). Read-only.",
            input_model=IamListPoliciesInput,
            handler=iam_list_policies,
            requires_approval=False,
        )
    )
