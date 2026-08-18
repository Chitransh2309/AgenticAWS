import boto3
from moto import mock_aws

from agentic_core.tools.base import ToolContext
from agentic_core.tools.lambda_tools import (
    LambdaCreateFunctionUrlConfigInput,
    LambdaDeleteFunctionInput,
    LambdaDeployFromDirectoryInput,
    LambdaDescribeFunctionInput,
    LambdaListFunctionsInput,
    LambdaListLayersInput,
    LambdaSetEnvironmentVariablesInput,
    lambda_create_function_url_config,
    lambda_delete_function,
    lambda_deploy_from_directory,
    lambda_describe_function,
    lambda_list_functions,
    lambda_list_layers,
    lambda_set_environment_variables,
    register_lambda_tools,
)
from agentic_core.tools.registry import ToolRegistry


def _make_ctx(region: str = "us-east-1") -> ToolContext:
    return ToolContext(client=lambda s: boto3.client(s, region_name=region), account_id="123", region=region)


@mock_aws
def test_lambda_deploy_creates_then_updates(tmp_path):
    ctx = _make_ctx()
    iam = ctx.client("iam")
    role_arn = iam.create_role(RoleName="lambda-role", AssumeRolePolicyDocument="{}")["Role"]["Arn"]

    (tmp_path / "handler.py").write_text("def handler(event, context):\n    return {'ok': True}\n")

    created = lambda_deploy_from_directory(
        ctx,
        LambdaDeployFromDirectoryInput(
            function_name="my-func", directory=str(tmp_path), runtime="python3.12", handler="handler.handler", role_arn=role_arn
        ),
    )
    assert created.success
    assert created.output["created"] is True

    updated = lambda_deploy_from_directory(
        ctx,
        LambdaDeployFromDirectoryInput(
            function_name="my-func", directory=str(tmp_path), runtime="python3.12", handler="handler.handler", role_arn=role_arn
        ),
    )
    assert updated.success
    assert updated.output["created"] is False

    listed = lambda_list_functions(ctx, LambdaListFunctionsInput())
    assert "my-func" in {f["name"] for f in listed.output["functions"]}

    described = lambda_describe_function(ctx, LambdaDescribeFunctionInput(function_name="my-func"))
    assert described.success
    assert described.output["name"] == "my-func"


@mock_aws
def test_lambda_deploy_sets_initial_env_vars_and_set_env_vars_merges(tmp_path):
    ctx = _make_ctx()
    iam = ctx.client("iam")
    role_arn = iam.create_role(RoleName="lambda-role", AssumeRolePolicyDocument="{}")["Role"]["Arn"]
    (tmp_path / "handler.py").write_text("def handler(event, context):\n    return {'ok': True}\n")

    lambda_deploy_from_directory(
        ctx,
        LambdaDeployFromDirectoryInput(
            function_name="my-func",
            directory=str(tmp_path),
            runtime="python3.12",
            handler="handler.handler",
            role_arn=role_arn,
            environment_variables={"A": "1"},
        ),
    )
    config = ctx.client("lambda").get_function_configuration(FunctionName="my-func")
    assert config["Environment"]["Variables"] == {"A": "1"}

    # Setting B should not silently wipe A -- update_function_configuration's
    # own Environment.Variables is a full replace, not a merge, so the tool
    # must merge with the function's current vars itself.
    result = lambda_set_environment_variables(
        ctx, LambdaSetEnvironmentVariablesInput(function_name="my-func", environment_variables={"B": "2"})
    )
    assert result.success
    assert result.output["environment_variables"] == {"A": "1", "B": "2"}


@mock_aws
def test_lambda_list_layers_structurally_succeeds():
    # moto returns no layer fixture data (a coverage gap, not exercised
    # here), but confirms the call shape/parsing is correct end-to-end.
    ctx = _make_ctx()
    result = lambda_list_layers(ctx, LambdaListLayersInput())
    assert result.success
    assert result.output["layers"] == []


@mock_aws
def test_lambda_function_url_config_and_delete(tmp_path):
    ctx = _make_ctx()
    iam = ctx.client("iam")
    role_arn = iam.create_role(RoleName="lambda-role", AssumeRolePolicyDocument="{}")["Role"]["Arn"]
    (tmp_path / "handler.py").write_text("def handler(event, context):\n    return {'ok': True}\n")
    lambda_deploy_from_directory(
        ctx,
        LambdaDeployFromDirectoryInput(
            function_name="my-func", directory=str(tmp_path), runtime="python3.12", handler="handler.handler", role_arn=role_arn
        ),
    )

    url_result = lambda_create_function_url_config(
        ctx, LambdaCreateFunctionUrlConfigInput(function_name="my-func", auth_type="NONE")
    )
    assert url_result.success
    assert url_result.output["function_url"].startswith("https://")

    deleted = lambda_delete_function(ctx, LambdaDeleteFunctionInput(function_name="my-func"))
    assert deleted.success
    assert "my-func" not in {f["name"] for f in lambda_list_functions(ctx, LambdaListFunctionsInput()).output["functions"]}


def test_lambda_public_exposure_and_destructive_tiers():
    registry = ToolRegistry()
    register_lambda_tools(registry)

    url_spec = registry.get("lambda_create_function_url_config")
    private = LambdaCreateFunctionUrlConfigInput(function_name="f")
    public = LambdaCreateFunctionUrlConfigInput(function_name="f", auth_type="NONE")
    assert url_spec.always_approvable(private) is True
    assert url_spec.always_approvable(public) is False

    assert registry.get("lambda_delete_function").always_approvable is False
