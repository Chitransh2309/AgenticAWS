from botocore.exceptions import ClientError
from pydantic import BaseModel

from agentic_core.tools.base import ToolContext, ToolResult, ToolSpec


class Ec2DescribeInstancesInput(BaseModel):
    instance_ids: list[str] | None = None


class Ec2StartInstancesInput(BaseModel):
    instance_ids: list[str]


class Ec2StopInstancesInput(BaseModel):
    instance_ids: list[str]


class Ec2RebootInstancesInput(BaseModel):
    instance_ids: list[str]


class Ec2TerminateInstancesInput(BaseModel):
    instance_ids: list[str]


class Ec2RunInstancesInput(BaseModel):
    image_id: str
    instance_type: str = "t3.micro"
    subnet_id: str | None = None
    security_group_ids: list[str] = []
    user_data: str | None = None
    tags: dict[str, str] = {}
    key_name: str | None = None
    min_count: int = 1
    max_count: int = 1


class Ec2DescribeVpcsInput(BaseModel):
    pass


class Ec2DescribeSubnetsInput(BaseModel):
    vpc_id: str | None = None


class Ec2DescribeSecurityGroupsInput(BaseModel):
    vpc_id: str | None = None


class Ec2CreateSecurityGroupInput(BaseModel):
    vpc_id: str
    name: str
    description: str


class Ec2AuthorizeSecurityGroupIngressInput(BaseModel):
    security_group_id: str
    protocol: str = "tcp"
    port: int
    cidr: str


class Ec2DescribeImagesInput(BaseModel):
    owners: list[str] = ["amazon"]  # "amazon" for AWS-owned AMIs, "self" for your own account's
    name_filter: str | None = None  # e.g. "al2023-ami-*-x86_64" -- EC2's own wildcard filter syntax
    architecture: str | None = None  # e.g. "x86_64", "arm64"
    max_results: int = 20


class Ec2DescribeKeyPairsInput(BaseModel):
    pass


class Ec2CreateKeyPairInput(BaseModel):
    key_name: str


class Ec2DeleteKeyPairInput(BaseModel):
    key_name: str


def ec2_describe_instances(ctx: ToolContext, params: Ec2DescribeInstancesInput) -> ToolResult:
    ec2 = ctx.client("ec2")
    try:
        kwargs = {"InstanceIds": params.instance_ids} if params.instance_ids else {}
        response = ec2.describe_instances(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])

    instances = [
        {
            "instance_id": i["InstanceId"],
            "state": i["State"]["Name"],
            "instance_type": i["InstanceType"],
            "public_ip": i.get("PublicIpAddress"),
            "private_ip": i.get("PrivateIpAddress"),
        }
        for reservation in response["Reservations"]
        for i in reservation["Instances"]
    ]
    return ToolResult(success=True, output={"instances": instances})


def ec2_start_instances(ctx: ToolContext, params: Ec2StartInstancesInput) -> ToolResult:
    ec2 = ctx.client("ec2")
    try:
        response = ec2.start_instances(InstanceIds=params.instance_ids)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])

    starting = [
        {
            "instance_id": s["InstanceId"],
            "previous_state": s["PreviousState"]["Name"],
            "current_state": s["CurrentState"]["Name"],
        }
        for s in response["StartingInstances"]
    ]
    return ToolResult(success=True, output={"instances": starting})


def ec2_stop_instances(ctx: ToolContext, params: Ec2StopInstancesInput) -> ToolResult:
    ec2 = ctx.client("ec2")
    try:
        response = ec2.stop_instances(InstanceIds=params.instance_ids)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])

    stopping = [
        {
            "instance_id": s["InstanceId"],
            "previous_state": s["PreviousState"]["Name"],
            "current_state": s["CurrentState"]["Name"],
        }
        for s in response["StoppingInstances"]
    ]
    return ToolResult(success=True, output={"instances": stopping})


def ec2_reboot_instances(ctx: ToolContext, params: Ec2RebootInstancesInput) -> ToolResult:
    ec2 = ctx.client("ec2")
    try:
        ec2.reboot_instances(InstanceIds=params.instance_ids)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"instance_ids": params.instance_ids, "status": "rebooting"})


def ec2_terminate_instances(ctx: ToolContext, params: Ec2TerminateInstancesInput) -> ToolResult:
    ec2 = ctx.client("ec2")
    try:
        response = ec2.terminate_instances(InstanceIds=params.instance_ids)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    terminating = [
        {
            "instance_id": s["InstanceId"],
            "previous_state": s["PreviousState"]["Name"],
            "current_state": s["CurrentState"]["Name"],
        }
        for s in response["TerminatingInstances"]
    ]
    return ToolResult(success=True, output={"instances": terminating})


def ec2_run_instances(ctx: ToolContext, params: Ec2RunInstancesInput) -> ToolResult:
    ec2 = ctx.client("ec2")
    kwargs: dict = {
        "ImageId": params.image_id,
        "InstanceType": params.instance_type,
        "MinCount": params.min_count,
        "MaxCount": params.max_count,
    }
    if params.subnet_id:
        kwargs["SubnetId"] = params.subnet_id
    if params.security_group_ids:
        kwargs["SecurityGroupIds"] = params.security_group_ids
    if params.user_data:
        kwargs["UserData"] = params.user_data
    if params.key_name:
        kwargs["KeyName"] = params.key_name
    if params.tags:
        kwargs["TagSpecifications"] = [
            {"ResourceType": "instance", "Tags": [{"Key": k, "Value": v} for k, v in params.tags.items()]}
        ]

    try:
        response = ec2.run_instances(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])

    instances = [
        {"instance_id": i["InstanceId"], "state": i["State"]["Name"]} for i in response["Instances"]
    ]
    return ToolResult(success=True, output={"instances": instances})


def ec2_describe_vpcs(ctx: ToolContext, params: Ec2DescribeVpcsInput) -> ToolResult:
    ec2 = ctx.client("ec2")
    try:
        response = ec2.describe_vpcs()
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    vpcs = [
        {"vpc_id": v["VpcId"], "is_default": v.get("IsDefault", False), "cidr_block": v.get("CidrBlock")}
        for v in response["Vpcs"]
    ]
    return ToolResult(success=True, output={"vpcs": vpcs})


def ec2_describe_subnets(ctx: ToolContext, params: Ec2DescribeSubnetsInput) -> ToolResult:
    ec2 = ctx.client("ec2")
    try:
        kwargs = {"Filters": [{"Name": "vpc-id", "Values": [params.vpc_id]}]} if params.vpc_id else {}
        response = ec2.describe_subnets(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    subnets = [
        {
            "subnet_id": s["SubnetId"],
            "vpc_id": s["VpcId"],
            "availability_zone": s.get("AvailabilityZone"),
            "cidr_block": s.get("CidrBlock"),
        }
        for s in response["Subnets"]
    ]
    return ToolResult(success=True, output={"subnets": subnets})


def ec2_describe_security_groups(ctx: ToolContext, params: Ec2DescribeSecurityGroupsInput) -> ToolResult:
    ec2 = ctx.client("ec2")
    try:
        kwargs = {"Filters": [{"Name": "vpc-id", "Values": [params.vpc_id]}]} if params.vpc_id else {}
        response = ec2.describe_security_groups(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    groups = [
        {"group_id": g["GroupId"], "name": g["GroupName"], "vpc_id": g.get("VpcId")}
        for g in response["SecurityGroups"]
    ]
    return ToolResult(success=True, output={"security_groups": groups})


def ec2_create_security_group(ctx: ToolContext, params: Ec2CreateSecurityGroupInput) -> ToolResult:
    ec2 = ctx.client("ec2")
    try:
        response = ec2.create_security_group(
            VpcId=params.vpc_id, GroupName=params.name, Description=params.description
        )
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"group_id": response["GroupId"]})


def ec2_authorize_security_group_ingress(
    ctx: ToolContext, params: Ec2AuthorizeSecurityGroupIngressInput
) -> ToolResult:
    ec2 = ctx.client("ec2")
    try:
        ec2.authorize_security_group_ingress(
            GroupId=params.security_group_id,
            IpPermissions=[
                {
                    "IpProtocol": params.protocol,
                    "FromPort": params.port,
                    "ToPort": params.port,
                    "IpRanges": [{"CidrIp": params.cidr}],
                }
            ],
        )
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(
        success=True,
        output={"security_group_id": params.security_group_id, "port": params.port, "cidr": params.cidr},
    )


def ec2_describe_images(ctx: ToolContext, params: Ec2DescribeImagesInput) -> ToolResult:
    """AMI IDs are region-specific and change often (Amazon ships new AL2023/
    Ubuntu/etc. AMIs regularly) -- a model guessing one from training data
    will usually get a stale or nonexistent ID for the current region. Always
    call this first and pick an exact image_id from the result."""
    ec2 = ctx.client("ec2")
    kwargs: dict = {"Owners": params.owners}
    filters = []
    if params.name_filter:
        filters.append({"Name": "name", "Values": [params.name_filter]})
    if params.architecture:
        filters.append({"Name": "architecture", "Values": [params.architecture]})
    if filters:
        kwargs["Filters"] = filters
    try:
        response = ec2.describe_images(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])

    images = sorted(response["Images"], key=lambda i: i.get("CreationDate", ""), reverse=True)[: params.max_results]
    result = [
        {
            "image_id": i["ImageId"],
            "name": i.get("Name"),
            "description": i.get("Description"),
            "architecture": i.get("Architecture"),
            "creation_date": i.get("CreationDate"),
        }
        for i in images
    ]
    return ToolResult(success=True, output={"images": result})


def ec2_describe_key_pairs(ctx: ToolContext, params: Ec2DescribeKeyPairsInput) -> ToolResult:
    ec2 = ctx.client("ec2")
    try:
        response = ec2.describe_key_pairs()
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    pairs = [{"key_name": k["KeyName"], "key_pair_id": k.get("KeyPairId")} for k in response["KeyPairs"]]
    return ToolResult(success=True, output={"key_pairs": pairs})


def ec2_create_key_pair(ctx: ToolContext, params: Ec2CreateKeyPairInput) -> ToolResult:
    """Returns the private key material once -- same reasoning as
    rds_create_instance's generated password: AWS never lets you retrieve it
    again after this call, and it necessarily flows through chat/audit
    history to reach the user, so say so plainly rather than understating it."""
    ec2 = ctx.client("ec2")
    try:
        response = ec2.create_key_pair(KeyName=params.key_name)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(
        success=True,
        output={
            "key_name": response["KeyName"],
            "key_pair_id": response.get("KeyPairId"),
            "private_key_material": response["KeyMaterial"],
            "note": "Save this private key now -- AWS will never let you retrieve it again, and it has "
            "already passed through chat/audit history to reach you.",
        },
    )


def ec2_delete_key_pair(ctx: ToolContext, params: Ec2DeleteKeyPairInput) -> ToolResult:
    ec2 = ctx.client("ec2")
    try:
        ec2.delete_key_pair(KeyName=params.key_name)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"key_name": params.key_name})


def _ingress_is_public(params: Ec2AuthorizeSecurityGroupIngressInput) -> bool:
    # Generalized public-exposure rule (plan §11.4.2, §15): opening a port to
    # the entire internet is hardened tier regardless of AWS service; a
    # narrower CIDR stays ordinary tier.
    return params.cidr == "0.0.0.0/0"


def register_ec2_tools(registry) -> None:
    registry.register(
        ToolSpec(
            name="ec2_describe_instances",
            description="List EC2 instances in the connected AWS account/region, optionally filtered by instance ID.",
            input_model=Ec2DescribeInstancesInput,
            handler=ec2_describe_instances,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_start_instances",
            description="Start one or more stopped EC2 instances.",
            input_model=Ec2StartInstancesInput,
            handler=ec2_start_instances,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_stop_instances",
            description="Stop one or more running EC2 instances.",
            input_model=Ec2StopInstancesInput,
            handler=ec2_stop_instances,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_reboot_instances",
            description="Reboot one or more EC2 instances.",
            input_model=Ec2RebootInstancesInput,
            handler=ec2_reboot_instances,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_terminate_instances",
            description="PERMANENTLY DELETE one or more EC2 instances and their instance-store data. This cannot be undone.",
            input_model=Ec2TerminateInstancesInput,
            handler=ec2_terminate_instances,
            requires_approval=True,
            always_approvable=False,
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_run_instances",
            description="Launch one or more new EC2 instances. image_id MUST come from ec2_describe_images's "
            "result -- call that first, never guess or recall an AMI ID. Accepts an optional user_data boot "
            "script, security_group_ids, and tags. Any user_data script starting a long-running process should "
            "register it with a supervisor (prefer a systemd unit over a bare 'nohup ... &') so it restarts "
            "on crash and on instance reboot.",
            input_model=Ec2RunInstancesInput,
            handler=ec2_run_instances,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_describe_vpcs",
            description="List VPCs in the connected account/region. Use to find a subnet before launching an instance.",
            input_model=Ec2DescribeVpcsInput,
            handler=ec2_describe_vpcs,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_describe_subnets",
            description="List subnets, optionally filtered by VPC ID.",
            input_model=Ec2DescribeSubnetsInput,
            handler=ec2_describe_subnets,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_describe_security_groups",
            description="List security groups, optionally filtered by VPC ID. Use to check whether a suitable "
            "group already exists before creating a duplicate.",
            input_model=Ec2DescribeSecurityGroupsInput,
            handler=ec2_describe_security_groups,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_create_security_group",
            description="Create a new security group in a VPC.",
            input_model=Ec2CreateSecurityGroupInput,
            handler=ec2_create_security_group,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_authorize_security_group_ingress",
            description="Open an inbound port on a security group. Opening to cidr=0.0.0.0/0 exposes it to the "
            "entire internet and requires explicit confirmation every time regardless of prior approvals.",
            input_model=Ec2AuthorizeSecurityGroupIngressInput,
            handler=ec2_authorize_security_group_ingress,
            requires_approval=True,
            always_approvable=lambda params: not _ingress_is_public(params),
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_describe_images",
            description="Find AMI IDs for ec2_run_instances. ALWAYS call this before ec2_run_instances and copy "
            "an exact image_id from the result -- never guess or recall one, AMI IDs are region-specific and "
            "change as AWS ships new images. Strongly recommend passing name_filter (e.g. "
            "'al2023-ami-*-x86_64' for Amazon Linux 2023) -- without one, this can return a very large, slow "
            "result set.",
            input_model=Ec2DescribeImagesInput,
            handler=ec2_describe_images,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_describe_key_pairs",
            description="List existing EC2 key pairs by name. Use to check whether a suitable key pair already "
            "exists before creating a new one.",
            input_model=Ec2DescribeKeyPairsInput,
            handler=ec2_describe_key_pairs,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_create_key_pair",
            description="Create a new EC2 key pair for SSH access. Returns the private key material once -- "
            "AWS never allows retrieving it again after this call.",
            input_model=Ec2CreateKeyPairInput,
            handler=ec2_create_key_pair,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="ec2_delete_key_pair",
            description="Delete an EC2 key pair. Does not affect instances already running with it, only "
            "future ones referencing this key pair name.",
            input_model=Ec2DeleteKeyPairInput,
            handler=ec2_delete_key_pair,
            requires_approval=True,
        )
    )
