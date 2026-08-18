import boto3
from moto import mock_aws

from agentic_core.tools.base import ToolContext
from agentic_core.tools.ec2_tools import (
    Ec2AuthorizeSecurityGroupIngressInput,
    Ec2CreateKeyPairInput,
    Ec2CreateSecurityGroupInput,
    Ec2DeleteKeyPairInput,
    Ec2DescribeImagesInput,
    Ec2DescribeKeyPairsInput,
    Ec2DescribeSecurityGroupsInput,
    Ec2DescribeSubnetsInput,
    Ec2DescribeVpcsInput,
    Ec2RebootInstancesInput,
    Ec2RunInstancesInput,
    Ec2TerminateInstancesInput,
    _ingress_is_public,
    ec2_authorize_security_group_ingress,
    ec2_create_key_pair,
    ec2_create_security_group,
    ec2_delete_key_pair,
    ec2_describe_images,
    ec2_describe_key_pairs,
    ec2_describe_security_groups,
    ec2_describe_subnets,
    ec2_describe_vpcs,
    ec2_reboot_instances,
    ec2_run_instances,
    ec2_terminate_instances,
)
from agentic_core.tools.registry import ToolRegistry


def _make_ctx(region: str = "us-east-1") -> ToolContext:
    return ToolContext(client=lambda s: boto3.client(s, region_name=region), account_id="123", region=region)


@mock_aws
def test_ec2_run_reboot_terminate_lifecycle():
    ctx = _make_ctx()
    vpc_id = ec2_describe_vpcs(ctx, Ec2DescribeVpcsInput()).output["vpcs"][0]["vpc_id"]

    run = ec2_run_instances(
        ctx,
        Ec2RunInstancesInput(image_id="ami-12345678", tags={"Name": "web1"}, user_data="#!/bin/bash\necho hi"),
    )
    assert run.success
    instance_id = run.output["instances"][0]["instance_id"]

    assert ec2_reboot_instances(ctx, Ec2RebootInstancesInput(instance_ids=[instance_id])).success

    terminate = ec2_terminate_instances(ctx, Ec2TerminateInstancesInput(instance_ids=[instance_id]))
    assert terminate.success
    assert terminate.output["instances"][0]["current_state"] == "shutting-down"


@mock_aws
def test_ec2_security_group_lifecycle():
    ctx = _make_ctx()
    vpc_id = ec2_describe_vpcs(ctx, Ec2DescribeVpcsInput()).output["vpcs"][0]["vpc_id"]

    subnets = ec2_describe_subnets(ctx, Ec2DescribeSubnetsInput(vpc_id=vpc_id))
    assert subnets.success
    assert len(subnets.output["subnets"]) > 0

    sg = ec2_create_security_group(ctx, Ec2CreateSecurityGroupInput(vpc_id=vpc_id, name="web-sg", description="test"))
    assert sg.success
    sg_id = sg.output["group_id"]

    ingress = ec2_authorize_security_group_ingress(
        ctx, Ec2AuthorizeSecurityGroupIngressInput(security_group_id=sg_id, port=80, cidr="0.0.0.0/0")
    )
    assert ingress.success

    groups = ec2_describe_security_groups(ctx, Ec2DescribeSecurityGroupsInput(vpc_id=vpc_id))
    assert "web-sg" in {g["name"] for g in groups.output["security_groups"]}


@mock_aws
def test_ec2_describe_images_filters_and_caps_results():
    ctx = _make_ctx()
    all_amazon = ec2_describe_images(ctx, Ec2DescribeImagesInput(max_results=5))
    assert all_amazon.success
    assert len(all_amazon.output["images"]) == 5

    windows_only = ec2_describe_images(ctx, Ec2DescribeImagesInput(name_filter="Windows*", max_results=50))
    assert windows_only.success
    assert all("windows" in i["name"].lower() for i in windows_only.output["images"])


@mock_aws
def test_ec2_key_pair_lifecycle():
    ctx = _make_ctx()
    created = ec2_create_key_pair(ctx, Ec2CreateKeyPairInput(key_name="deploy-demo-key"))
    assert created.success
    assert created.output["private_key_material"]  # real, non-empty key material returned once

    listed = ec2_describe_key_pairs(ctx, Ec2DescribeKeyPairsInput())
    assert "deploy-demo-key" in {k["key_name"] for k in listed.output["key_pairs"]}

    deleted = ec2_delete_key_pair(ctx, Ec2DeleteKeyPairInput(key_name="deploy-demo-key"))
    assert deleted.success
    listed_after = ec2_describe_key_pairs(ctx, Ec2DescribeKeyPairsInput())
    assert "deploy-demo-key" not in {k["key_name"] for k in listed_after.output["key_pairs"]}


def test_ingress_public_exposure_rule():
    """The generalized public-exposure rule (plan §11.4.2, §15): cidr=0.0.0.0/0
    is hardened tier, anything narrower stays ordinary tier."""
    public = Ec2AuthorizeSecurityGroupIngressInput(security_group_id="sg-1", port=80, cidr="0.0.0.0/0")
    private = Ec2AuthorizeSecurityGroupIngressInput(security_group_id="sg-1", port=80, cidr="10.0.0.0/8")
    assert _ingress_is_public(public) is True
    assert _ingress_is_public(private) is False


def test_ingress_always_approvable_resolves_through_registry():
    """ToolSpec.always_approvable can be a callable evaluated against the
    parsed input -- confirm the registered spec for this tool is callable
    and resolves correctly for both a public and a scoped CIDR."""
    from agentic_core.tools.ec2_tools import register_ec2_tools

    registry = ToolRegistry()
    register_ec2_tools(registry)
    spec = registry.get("ec2_authorize_security_group_ingress")
    assert callable(spec.always_approvable)

    public = Ec2AuthorizeSecurityGroupIngressInput(security_group_id="sg-1", port=80, cidr="0.0.0.0/0")
    private = Ec2AuthorizeSecurityGroupIngressInput(security_group_id="sg-1", port=80, cidr="10.0.0.0/8")
    assert spec.always_approvable(public) is False
    assert spec.always_approvable(private) is True

    # Hardened-destructive tools stay a plain, unconditional bool.
    terminate_spec = registry.get("ec2_terminate_instances")
    assert terminate_spec.always_approvable is False
