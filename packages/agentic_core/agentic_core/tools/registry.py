from agentic_core.tools.base import ToolSpec
from agentic_core.tools.billing_tools import register_billing_tools
from agentic_core.tools.cloudwatch_tools import register_cloudwatch_tools
from agentic_core.tools.ec2_tools import register_ec2_tools
from agentic_core.tools.ecs_eks_tools import register_ecs_eks_tools
from agentic_core.tools.elasticbeanstalk_tools import register_elasticbeanstalk_tools
from agentic_core.tools.iam_tools import register_iam_tools
from agentic_core.tools.lambda_tools import register_lambda_tools
from agentic_core.tools.rds_tools import register_rds_tools
from agentic_core.tools.s3_tools import register_s3_tools


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        return self._tools[name]

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def all(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def build_openai_tool_config(self) -> list[dict]:
        """Produces the tools=[...] array for the OpenAI Chat Completions
        call directly from each ToolSpec's Pydantic input_model (plan §11.3)."""
        return [
            {
                "type": "function",
                "function": {
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": spec.input_model.model_json_schema(),
                },
            }
            for spec in self._tools.values()
        ]


def register_default_aws_tools(registry: ToolRegistry) -> None:
    """All AWS tool families (plan §18 Phase 2/3) -- fs_tools is deliberately
    excluded here since it isn't AWS-credential-gated at all, and is
    registered separately by each app only when a ProjectFileSource is
    actually available (plan §11.7). Exposed on its own (not just via
    build_default_registry) so a caller that already has a registry with
    other tools in it (e.g. the CLI's always-on fs_tools) can add the AWS
    families into that same registry instead of building a second one.
    """
    register_ec2_tools(registry)
    register_s3_tools(registry)
    register_lambda_tools(registry)
    register_cloudwatch_tools(registry)
    register_elasticbeanstalk_tools(registry)
    register_rds_tools(registry)
    register_iam_tools(registry)
    register_billing_tools(registry)
    register_ecs_eks_tools(registry)


def build_default_registry() -> ToolRegistry:
    registry = ToolRegistry()
    register_default_aws_tools(registry)
    return registry
