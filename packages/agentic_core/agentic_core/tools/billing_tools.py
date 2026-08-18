from botocore.exceptions import ClientError
from pydantic import BaseModel

from agentic_core.tools.base import ToolContext, ToolResult, ToolSpec


class BillingGetCostAndUsageInput(BaseModel):
    start_date: str  # YYYY-MM-DD
    end_date: str  # YYYY-MM-DD
    granularity: str = "MONTHLY"  # DAILY | MONTHLY | HOURLY
    group_by_dimension: str | None = None  # e.g. "SERVICE", "LINKED_ACCOUNT", "REGION" -- see billing_get_dimension_values
    filter_dimension: str | None = None  # e.g. "SERVICE" -- must be paired with filter_values
    filter_values: list[str] = []


class BillingGetCostForecastInput(BaseModel):
    start_date: str
    end_date: str
    granularity: str = "MONTHLY"


class BillingGetDimensionValuesInput(BaseModel):
    dimension: str  # e.g. "SERVICE", "LINKED_ACCOUNT", "REGION", "USAGE_TYPE"
    start_date: str
    end_date: str


def billing_get_cost_and_usage(ctx: ToolContext, params: BillingGetCostAndUsageInput) -> ToolResult:
    ce = ctx.client("ce")
    kwargs: dict = {
        "TimePeriod": {"Start": params.start_date, "End": params.end_date},
        "Granularity": params.granularity,
        "Metrics": ["UnblendedCost"],
    }
    if params.group_by_dimension:
        kwargs["GroupBy"] = [{"Type": "DIMENSION", "Key": params.group_by_dimension}]
    if params.filter_dimension and params.filter_values:
        kwargs["Filter"] = {"Dimensions": {"Key": params.filter_dimension, "Values": params.filter_values}}
    try:
        response = ce.get_cost_and_usage(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    periods = []
    for r in response["ResultsByTime"]:
        if r.get("Groups"):
            groups = [
                {"keys": g["Keys"], "amount": g["Metrics"]["UnblendedCost"]["Amount"], "unit": g["Metrics"]["UnblendedCost"]["Unit"]}
                for g in r["Groups"]
            ]
            periods.append({"start": r["TimePeriod"]["Start"], "end": r["TimePeriod"]["End"], "groups": groups})
        else:
            periods.append(
                {
                    "start": r["TimePeriod"]["Start"],
                    "end": r["TimePeriod"]["End"],
                    "amount": r["Total"]["UnblendedCost"]["Amount"],
                    "unit": r["Total"]["UnblendedCost"]["Unit"],
                }
            )
    return ToolResult(success=True, output={"periods": periods})


def billing_get_cost_forecast(ctx: ToolContext, params: BillingGetCostForecastInput) -> ToolResult:
    ce = ctx.client("ce")
    try:
        response = ce.get_cost_forecast(
            TimePeriod={"Start": params.start_date, "End": params.end_date},
            Metric="UNBLENDED_COST",
            Granularity=params.granularity,
        )
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"total": response["Total"]["Amount"], "unit": response["Total"]["Unit"]})


def billing_get_dimension_values(ctx: ToolContext, params: BillingGetDimensionValuesInput) -> ToolResult:
    """Discover valid values for a Cost Explorer dimension (e.g. which
    service names actually appear in the account's usage) before filtering
    billing_get_cost_and_usage by one -- a guessed filter value (e.g.
    "EC2" instead of the real "Amazon Elastic Compute Cloud - Compute")
    just silently returns zero results, not an error.

    Note for test authors: moto raises a plain NotImplementedError (not a
    ClientError) for this action -- a moto coverage gap, not something that
    happens against real AWS -- same as rds_describe_engine_versions.
    """
    ce = ctx.client("ce")
    try:
        response = ce.get_dimension_values(
            TimePeriod={"Start": params.start_date, "End": params.end_date}, Dimension=params.dimension
        )
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    values = [d["Value"] for d in response.get("DimensionValues", [])]
    return ToolResult(success=True, output={"dimension": params.dimension, "values": values})


def register_billing_tools(registry) -> None:
    registry.register(
        ToolSpec(
            name="billing_get_dimension_values",
            description="Discover valid values for a Cost Explorer dimension (e.g. SERVICE, LINKED_ACCOUNT, "
            "REGION) that actually appear in this account's usage. Call this before filtering "
            "billing_get_cost_and_usage by a dimension value -- a guessed/remembered value that doesn't exactly "
            "match just silently returns zero results, not an error. Read-only.",
            input_model=BillingGetDimensionValuesInput,
            handler=billing_get_dimension_values,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="billing_get_cost_and_usage",
            description="Get actual AWS cost over a date range, broken down by time period (daily/monthly), "
            "optionally grouped by a dimension (group_by_dimension) or filtered to specific dimension values "
            "(filter_dimension + filter_values -- get exact values from billing_get_dimension_values first, "
            "don't guess). Read-only.",
            input_model=BillingGetCostAndUsageInput,
            handler=billing_get_cost_and_usage,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="billing_get_cost_forecast",
            description="Get a forecasted AWS cost for a future date range. Read-only.",
            input_model=BillingGetCostForecastInput,
            handler=billing_get_cost_forecast,
            requires_approval=False,
        )
    )
