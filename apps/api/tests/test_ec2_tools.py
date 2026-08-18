import boto3
from moto import mock_aws

from agentic_core.tools.base import ToolContext
from agentic_core.tools.ec2_tools import (
    Ec2DescribeInstancesInput,
    Ec2StartInstancesInput,
    Ec2StopInstancesInput,
    ec2_describe_instances,
    ec2_start_instances,
    ec2_stop_instances,
    register_ec2_tools,
)
from agentic_core.tools.registry import ToolRegistry


def _make_ctx(region: str = "us-east-1") -> ToolContext:
    return ToolContext(client=lambda service: boto3.client(service, region_name=region), account_id=None, region=region)


@mock_aws
def test_ec2_lifecycle():
    ctx = _make_ctx()
    ec2 = ctx.client("ec2")
    created = ec2.run_instances(ImageId="ami-12345678", MinCount=1, MaxCount=1, InstanceType="t3.micro")
    instance_id = created["Instances"][0]["InstanceId"]

    describe_result = ec2_describe_instances(ctx, Ec2DescribeInstancesInput(instance_ids=[instance_id]))
    assert describe_result.success
    assert describe_result.output["instances"][0]["instance_id"] == instance_id
    assert describe_result.output["instances"][0]["state"] == "running"

    stop_result = ec2_stop_instances(ctx, Ec2StopInstancesInput(instance_ids=[instance_id]))
    assert stop_result.success
    assert stop_result.output["instances"][0]["current_state"] == "stopping"

    ec2.get_waiter("instance_stopped").wait(InstanceIds=[instance_id])

    start_result = ec2_start_instances(ctx, Ec2StartInstancesInput(instance_ids=[instance_id]))
    assert start_result.success
    assert start_result.output["instances"][0]["current_state"] == "pending"


def test_registry_openai_tool_config():
    registry = ToolRegistry()
    register_ec2_tools(registry)
    config = registry.build_openai_tool_config()
    names = {entry["function"]["name"] for entry in config}
    assert {"ec2_describe_instances", "ec2_start_instances", "ec2_stop_instances"} <= names
    assert all(entry["type"] == "function" for entry in config)

    stop_spec = registry.get("ec2_stop_instances")
    assert stop_spec.requires_approval is True
    start_spec = registry.get("ec2_start_instances")
    assert start_spec.requires_approval is False
