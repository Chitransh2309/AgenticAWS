from datetime import datetime, timezone

import boto3
from moto import mock_aws

from agentic_core.tools.base import ToolContext
from agentic_core.tools.cloudwatch_tools import (
    CloudWatchDescribeAlarmsInput,
    CloudWatchDescribeLogGroupsInput,
    CloudWatchFilterLogEventsInput,
    CloudWatchListMetricsInput,
    cloudwatch_describe_alarms,
    cloudwatch_describe_log_groups,
    cloudwatch_filter_log_events,
    cloudwatch_list_metrics,
)


def _make_ctx(region: str = "us-east-1") -> ToolContext:
    return ToolContext(client=lambda s: boto3.client(s, region_name=region), account_id="123", region=region)


@mock_aws
def test_cloudwatch_describe_alarms():
    ctx = _make_ctx()
    cw = ctx.client("cloudwatch")
    cw.put_metric_alarm(
        AlarmName="high-cpu",
        MetricName="CPUUtilization",
        Namespace="AWS/EC2",
        Statistic="Average",
        Period=300,
        EvaluationPeriods=1,
        Threshold=80.0,
        ComparisonOperator="GreaterThanThreshold",
    )
    result = cloudwatch_describe_alarms(ctx, CloudWatchDescribeAlarmsInput())
    assert result.success
    assert result.output["alarms"][0]["name"] == "high-cpu"


@mock_aws
def test_cloudwatch_filter_log_events():
    ctx = _make_ctx()
    logs = ctx.client("logs")
    logs.create_log_group(logGroupName="/my/app")
    logs.create_log_stream(logGroupName="/my/app", logStreamName="stream1")
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    logs.put_log_events(
        logGroupName="/my/app", logStreamName="stream1", logEvents=[{"timestamp": now_ms, "message": "hello world"}]
    )

    result = cloudwatch_filter_log_events(ctx, CloudWatchFilterLogEventsInput(log_group_name="/my/app"))
    assert result.success
    assert result.output["events"][0]["message"] == "hello world"


@mock_aws
def test_cloudwatch_list_metrics_discovers_published_metrics():
    ctx = _make_ctx()
    cw = ctx.client("cloudwatch")
    cw.put_metric_data(Namespace="MyApp", MetricData=[{"MetricName": "Requests", "Value": 1.0}])

    result = cloudwatch_list_metrics(ctx, CloudWatchListMetricsInput(namespace="MyApp"))
    assert result.success
    assert result.output["metrics"][0]["metric_name"] == "Requests"

    empty = cloudwatch_list_metrics(ctx, CloudWatchListMetricsInput(namespace="NoSuchNamespace"))
    assert empty.success
    assert empty.output["metrics"] == []


@mock_aws
def test_cloudwatch_describe_log_groups_discovers_and_filters_by_prefix():
    ctx = _make_ctx()
    logs = ctx.client("logs")
    logs.create_log_group(logGroupName="/aws/lambda/my-func")
    logs.create_log_group(logGroupName="/my/app")

    result = cloudwatch_describe_log_groups(ctx, CloudWatchDescribeLogGroupsInput())
    assert result.success
    assert {g["name"] for g in result.output["log_groups"]} == {"/aws/lambda/my-func", "/my/app"}

    filtered = cloudwatch_describe_log_groups(ctx, CloudWatchDescribeLogGroupsInput(name_prefix="/aws/lambda"))
    assert {g["name"] for g in filtered.output["log_groups"]} == {"/aws/lambda/my-func"}
