import io
import json
import zipfile
from pathlib import Path

from botocore.exceptions import ClientError
from pydantic import BaseModel

from agentic_core.tools.base import ToolContext, ToolResult, ToolSpec


class LambdaListFunctionsInput(BaseModel):
    pass


class LambdaDescribeFunctionInput(BaseModel):
    function_name: str


class LambdaInvokeInput(BaseModel):
    function_name: str
    payload: dict = {}


class LambdaDeployFromDirectoryInput(BaseModel):
    function_name: str
    directory: str
    runtime: str
    handler: str
    role_arn: str
    environment_variables: dict[str, str] = {}


class LambdaSetEnvironmentVariablesInput(BaseModel):
    function_name: str
    environment_variables: dict[str, str]


class LambdaDeleteFunctionInput(BaseModel):
    function_name: str


class LambdaListLayersInput(BaseModel):
    pass


class LambdaCreateFunctionUrlConfigInput(BaseModel):
    function_name: str
    auth_type: str = "AWS_IAM"  # "AWS_IAM" (default, private) or "NONE" (public, no auth at all)


def _zip_directory(directory: str) -> bytes:
    root = Path(directory)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in root.rglob("*"):
            if file_path.is_file():
                zf.write(file_path, file_path.relative_to(root))
    return buffer.getvalue()


def lambda_list_functions(ctx: ToolContext, params: LambdaListFunctionsInput) -> ToolResult:
    client = ctx.client("lambda")
    try:
        response = client.list_functions()
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    functions = [
        {"name": f["FunctionName"], "runtime": f.get("Runtime"), "last_modified": f["LastModified"]}
        for f in response["Functions"]
    ]
    return ToolResult(success=True, output={"functions": functions})


def lambda_describe_function(ctx: ToolContext, params: LambdaDescribeFunctionInput) -> ToolResult:
    client = ctx.client("lambda")
    try:
        response = client.get_function(FunctionName=params.function_name)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    config = response["Configuration"]
    return ToolResult(
        success=True,
        output={
            "name": config["FunctionName"],
            "runtime": config.get("Runtime"),
            "state": config.get("State"),
            "last_modified": config.get("LastModified"),
        },
    )


def lambda_invoke(ctx: ToolContext, params: LambdaInvokeInput) -> ToolResult:
    client = ctx.client("lambda")
    try:
        response = client.invoke(FunctionName=params.function_name, Payload=json.dumps(params.payload).encode())
        payload = response["Payload"].read().decode()
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    if response.get("FunctionError"):
        return ToolResult(success=False, error=f"Function error: {payload}")
    return ToolResult(success=True, output={"status_code": response["StatusCode"], "payload": payload})


def lambda_deploy_from_directory(ctx: ToolContext, params: LambdaDeployFromDirectoryInput) -> ToolResult:
    root = Path(params.directory)
    if not root.is_dir():
        return ToolResult(success=False, error=f"No such local directory: {params.directory}")
    zip_bytes = _zip_directory(params.directory)

    client = ctx.client("lambda")
    try:
        exists = True
        try:
            client.get_function(FunctionName=params.function_name)
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ResourceNotFoundException":
                exists = False
            else:
                raise

        if exists:
            response = client.update_function_code(FunctionName=params.function_name, ZipFile=zip_bytes)
        else:
            kwargs = {
                "FunctionName": params.function_name,
                "Runtime": params.runtime,
                "Role": params.role_arn,
                "Handler": params.handler,
                "Code": {"ZipFile": zip_bytes},
            }
            if params.environment_variables:
                kwargs["Environment"] = {"Variables": params.environment_variables}
            response = client.create_function(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])

    return ToolResult(
        success=True,
        output={"function_name": params.function_name, "created": not exists, "arn": response.get("FunctionArn")},
    )


def lambda_set_environment_variables(ctx: ToolContext, params: LambdaSetEnvironmentVariablesInput) -> ToolResult:
    """Merges into (rather than replaces) the function's existing env vars --
    Lambda's own update_function_configuration API replaces the whole
    Variables map, which would otherwise silently wipe unrelated vars."""
    client = ctx.client("lambda")
    try:
        current = client.get_function_configuration(FunctionName=params.function_name)
        merged = {**current.get("Environment", {}).get("Variables", {}), **params.environment_variables}
        response = client.update_function_configuration(
            FunctionName=params.function_name, Environment={"Variables": merged}
        )
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(
        success=True,
        output={"function_name": params.function_name, "environment_variables": merged, "state": response.get("State")},
    )


def lambda_delete_function(ctx: ToolContext, params: LambdaDeleteFunctionInput) -> ToolResult:
    client = ctx.client("lambda")
    try:
        client.delete_function(FunctionName=params.function_name)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"function_name": params.function_name})


def lambda_list_layers(ctx: ToolContext, params: LambdaListLayersInput) -> ToolResult:
    client = ctx.client("lambda")
    try:
        response = client.list_layers()
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    layers = [
        {
            "layer_name": layer["LayerName"],
            "latest_version": layer.get("LatestMatchingVersion", {}).get("Version"),
            "arn": layer.get("LatestMatchingVersion", {}).get("LayerVersionArn"),
        }
        for layer in response["Layers"]
    ]
    return ToolResult(success=True, output={"layers": layers})


def lambda_create_function_url_config(
    ctx: ToolContext, params: LambdaCreateFunctionUrlConfigInput
) -> ToolResult:
    """auth_type="NONE" is the generalized public-exposure trigger here (plan
    §15) -- a Function URL with no auth is directly, publicly invokable over
    HTTP by anyone, same class of risk as s3_enable_static_hosting."""
    client = ctx.client("lambda")
    try:
        response = client.create_function_url_config(FunctionName=params.function_name, AuthType=params.auth_type)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(
        success=True,
        output={"function_name": params.function_name, "function_url": response["FunctionUrl"], "auth_type": params.auth_type},
    )


def _function_url_is_public(params: LambdaCreateFunctionUrlConfigInput) -> bool:
    return params.auth_type == "NONE"


def register_lambda_tools(registry) -> None:
    registry.register(
        ToolSpec(
            name="lambda_list_functions",
            description="List Lambda functions in the connected account/region.",
            input_model=LambdaListFunctionsInput,
            handler=lambda_list_functions,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="lambda_describe_function",
            description="Get details about a Lambda function (runtime, state, last modified).",
            input_model=LambdaDescribeFunctionInput,
            handler=lambda_describe_function,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="lambda_invoke",
            description="Invoke a Lambda function synchronously with a JSON payload and return its response.",
            input_model=LambdaInvokeInput,
            handler=lambda_invoke,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="lambda_deploy_from_directory",
            description="Package a local directory (zipped in-memory) and deploy it as a Lambda function -- "
            "creates the function if it doesn't exist yet, otherwise updates its code. environment_variables "
            "only take effect when the function is first CREATED (Lambda's own API doesn't accept them on a "
            "code-only update) -- use lambda_set_environment_variables to change vars on a function that "
            "already exists.",
            input_model=LambdaDeployFromDirectoryInput,
            handler=lambda_deploy_from_directory,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="lambda_set_environment_variables",
            description="Set/update environment variables on an existing Lambda function (merges with its "
            "current vars, doesn't replace them) -- e.g. pointing it at a database URL or another service's "
            "URL once known. Does not redeploy code.",
            input_model=LambdaSetEnvironmentVariablesInput,
            handler=lambda_set_environment_variables,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="lambda_list_layers",
            description="List available Lambda layers (shared code/dependencies) in this account/region.",
            input_model=LambdaListLayersInput,
            handler=lambda_list_layers,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="lambda_create_function_url_config",
            description="Give a Lambda function its own HTTPS URL for direct invocation (no API Gateway "
            "needed). auth_type='AWS_IAM' (default) requires SigV4-signed requests; auth_type='NONE' makes it "
            "PUBLICLY INVOKABLE by anyone with the URL, no authentication at all, and requires explicit "
            "confirmation every time regardless of prior approvals.",
            input_model=LambdaCreateFunctionUrlConfigInput,
            handler=lambda_create_function_url_config,
            requires_approval=True,
            always_approvable=lambda params: not _function_url_is_public(params),
        )
    )
    registry.register(
        ToolSpec(
            name="lambda_delete_function",
            description="PERMANENTLY delete a Lambda function. This cannot be undone.",
            input_model=LambdaDeleteFunctionInput,
            handler=lambda_delete_function,
            requires_approval=True,
            always_approvable=False,
        )
    )
