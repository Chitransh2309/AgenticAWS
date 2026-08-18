from datetime import datetime, timedelta, timezone

from botocore.exceptions import ClientError
from pydantic import BaseModel

from agentic_core.tools.base import ToolContext, ToolResult, ToolSpec


class CloudWatchGetMetricStatisticsInput(BaseModel):
    namespace: str
    metric_name: str
    dimensions: dict[str, str] = {}
    stat: str = "Average"
    period_seconds: int = 300
    minutes_back: int = 60


class CloudWatchDescribeAlarmsInput(BaseModel):
    state_value: str | None = None  # OK | ALARM | INSUFFICIENT_DATA


class CloudWatchFilterLogEventsInput(BaseModel):
    log_group_name: str
    filter_pattern: str | None = None
    minutes_back: int = 60


class CloudWatchListMetricsInput(BaseModel):
    namespace: str | None = None
    metric_name: str | None = None
    max_results: int = 50


class CloudWatchDescribeLogGroupsInput(BaseModel):
    name_prefix: str | None = None
    max_results: int = 50


def cloudwatch_get_metric_statistics(ctx: ToolContext, params: CloudWatchGetMetricStatisticsInput) -> ToolResult:
    client = ctx.client("cloudwatch")
    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=params.minutes_back)
    try:
        response = client.get_metric_statistics(
            Namespace=params.namespace,
            MetricName=params.metric_name,
            Dimensions=[{"Name": k, "Value": v} for k, v in params.dimensions.items()],
            StartTime=start,
            EndTime=end,
            Period=params.period_seconds,
            Statistics=[params.stat],
        )
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    datapoints = sorted(
        (
            {"timestamp": dp["Timestamp"].isoformat(), "value": dp[params.stat], "unit": dp.get("Unit")}
            for dp in response["Datapoints"]
        ),
        key=lambda d: d["timestamp"],
    )
    return ToolResult(success=True, output={"datapoints": datapoints})


def cloudwatch_describe_alarms(ctx: ToolContext, params: CloudWatchDescribeAlarmsInput) -> ToolResult:
    client = ctx.client("cloudwatch")
    try:
        kwargs = {"StateValue": params.state_value} if params.state_value else {}
        response = client.describe_alarms(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    alarms = [
        {"name": a["AlarmName"], "state": a["StateValue"], "metric": a.get("MetricName")}
        for a in response.get("MetricAlarms", [])
    ]
    return ToolResult(success=True, output={"alarms": alarms})


def cloudwatch_filter_log_events(ctx: ToolContext, params: CloudWatchFilterLogEventsInput) -> ToolResult:
    client = ctx.client("logs")
    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=params.minutes_back)
    try:
        kwargs = {
            "logGroupName": params.log_group_name,
            "startTime": int(start.timestamp() * 1000),
            "endTime": int(end.timestamp() * 1000),
        }
        if params.filter_pattern:
            kwargs["filterPattern"] = params.filter_pattern
        response = client.filter_log_events(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    events = [{"timestamp": e["timestamp"], "message": e["message"]} for e in response.get("events", [])]
    return ToolResult(success=True, output={"events": events})


def cloudwatch_list_metrics(ctx: ToolContext, params: CloudWatchListMetricsInput) -> ToolResult:
    """Discover what namespace/metric_name/dimension combinations actually
    exist before calling cloudwatch_get_metric_statistics -- guessing a
    metric name that was never published just returns an empty, silent
    result with no indication anything is wrong."""
    client = ctx.client("cloudwatch")
    kwargs = {}
    if params.namespace:
        kwargs["Namespace"] = params.namespace
    if params.metric_name:
        kwargs["MetricName"] = params.metric_name
    try:
        response = client.list_metrics(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    metrics = [
        {
            "namespace": m["Namespace"],
            "metric_name": m["MetricName"],
            "dimensions": {d["Name"]: d["Value"] for d in m.get("Dimensions", [])},
        }
        for m in response["Metrics"][: params.max_results]
    ]
    return ToolResult(success=True, output={"metrics": metrics, "total_matches": len(response["Metrics"])})


def cloudwatch_describe_log_groups(ctx: ToolContext, params: CloudWatchDescribeLogGroupsInput) -> ToolResult:
    """Discover actual log group names before calling
    cloudwatch_filter_log_events -- guessing a name (e.g. a common
    convention like "/aws/lambda/<function>") can silently miss if the real
    name differs even slightly."""
    client = ctx.client("logs")
    kwargs = {"limit": params.max_results}
    if params.name_prefix:
        kwargs["logGroupNamePrefix"] = params.name_prefix
    try:
        response = client.describe_log_groups(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    groups = [
        {"name": g["logGroupName"], "stored_bytes": g.get("storedBytes"), "retention_days": g.get("retentionInDays")}
        for g in response["logGroups"]
    ]
    return ToolResult(success=True, output={"log_groups": groups})


def register_cloudwatch_tools(registry) -> None:
    registry.register(
        ToolSpec(
            name="cloudwatch_list_metrics",
            description="Discover what metric_name/dimension combinations actually exist for a namespace. "
            "Call this before cloudwatch_get_metric_statistics if unsure of the exact metric name -- a "
            "namespace/metric that was never published just returns an empty result with no error.",
            input_model=CloudWatchListMetricsInput,
            handler=cloudwatch_list_metrics,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="cloudwatch_get_metric_statistics",
            description="Get CloudWatch metric datapoints (e.g. CPUUtilization) for a namespace/metric over a "
            "recent time window. Use cloudwatch_list_metrics first if unsure of the exact metric name.",
            input_model=CloudWatchGetMetricStatisticsInput,
            handler=cloudwatch_get_metric_statistics,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="cloudwatch_describe_alarms",
            description="List CloudWatch alarms, optionally filtered by state (OK, ALARM, INSUFFICIENT_DATA).",
            input_model=CloudWatchDescribeAlarmsInput,
            handler=cloudwatch_describe_alarms,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="cloudwatch_describe_log_groups",
            description="Discover actual CloudWatch Logs log group names, optionally filtered by prefix. Call "
            "this before cloudwatch_filter_log_events if unsure of the exact log group name.",
            input_model=CloudWatchDescribeLogGroupsInput,
            handler=cloudwatch_describe_log_groups,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="cloudwatch_filter_log_events",
            description="Search a CloudWatch Logs log group for recent events, optionally matching a filter "
            "pattern. Use cloudwatch_describe_log_groups first if unsure of the exact log group name.",
            input_model=CloudWatchFilterLogEventsInput,
            handler=cloudwatch_filter_log_events,
            requires_approval=False,
        )
    )
