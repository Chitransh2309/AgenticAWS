import boto3
from moto import mock_aws

from agentic_core.tools.base import ToolContext
from agentic_core.tools.elasticbeanstalk_tools import (
    EbCreateApplicationInput,
    EbDescribeEnvironmentsInput,
    EbListAvailableSolutionStacksInput,
    _env_vars_to_option_settings,
    eb_create_application,
    eb_describe_environments,
    eb_list_available_solution_stacks,
)
from agentic_core.tools.registry import ToolRegistry
from agentic_core.tools.elasticbeanstalk_tools import register_elasticbeanstalk_tools


def _make_ctx(region: str = "us-east-1") -> ToolContext:
    return ToolContext(client=lambda s: boto3.client(s, region_name=region), account_id="123", region=region)


@mock_aws
def test_eb_create_application_and_describe_environments():
    # moto's Elastic Beanstalk mock only implements create_application/
    # describe_environments/list_available_solution_stacks -- the rest of
    # this module (deploy_from_directory, create_environment, etc.) follows
    # the identical boto3-call pattern already verified elsewhere in this
    # suite but can't be exercised against moto for this particular service.
    ctx = _make_ctx()
    created = eb_create_application(ctx, EbCreateApplicationInput(name="my-app", description="test"))
    assert created.success

    envs = eb_describe_environments(ctx, EbDescribeEnvironmentsInput(application_name="my-app"))
    assert envs.success
    assert envs.output["environments"] == []


@mock_aws
def test_eb_list_available_solution_stacks_filters_by_name():
    ctx = _make_ctx()
    all_stacks = eb_list_available_solution_stacks(ctx, EbListAvailableSolutionStacksInput())
    assert all_stacks.success
    assert len(all_stacks.output["solution_stacks"]) > 0

    filtered = eb_list_available_solution_stacks(ctx, EbListAvailableSolutionStacksInput(name_filter="node.js"))
    assert filtered.success
    assert all("node.js" in s.lower() for s in filtered.output["solution_stacks"])
    # exact strings from moto's own fixture data -- this is what closes the
    # loop on the model guessing a stale/wrong platform string itself.
    assert len(filtered.output["solution_stacks"]) < len(all_stacks.output["solution_stacks"])


def test_eb_create_environment_is_hardened_tier():
    registry = ToolRegistry()
    register_elasticbeanstalk_tools(registry)
    assert registry.get("eb_create_environment").always_approvable is False
    assert registry.get("eb_terminate_environment").always_approvable is False
    assert registry.get("eb_delete_application").always_approvable is False
    assert registry.get("eb_deploy_version").always_approvable is True


def test_eb_set_environment_variables_is_ordinary_tier():
    # Setting env vars on an already-running environment doesn't change its
    # public-exposure status -- should require approval like any mutating
    # call, but not be hardened tier the way *creating* the environment is.
    registry = ToolRegistry()
    register_elasticbeanstalk_tools(registry)
    spec = registry.get("eb_set_environment_variables")
    assert spec.requires_approval is True
    assert spec.always_approvable is True


def test_env_vars_to_option_settings():
    # eb_create_environment/eb_set_environment_variables both funnel through
    # this -- confirms the translation into EB's raw OptionSettings shape is
    # correct without needing moto's create_environment (not implemented by
    # moto's Elastic Beanstalk mock, see the module-level note above).
    settings = _env_vars_to_option_settings({"DATABASE_URL": "postgres://x", "DEBUG": "false"})
    assert {"Namespace": "aws:elasticbeanstalk:application:environment", "OptionName": "DATABASE_URL", "Value": "postgres://x"} in settings
    assert {"Namespace": "aws:elasticbeanstalk:application:environment", "OptionName": "DEBUG", "Value": "false"} in settings
