"""Cancellable poll-until helper (plan §11.6). Deliberately reimplements the
needed subset of botocore waiter semantics as an explicit loop, rather than
calling botocore's blocking, non-cancellable Waiter.wait(), so a cancellation
flag can be checked between polls. Each app drives this with its own
concurrency model (plan §14): web wraps it in a Celery task, CLI runs it as
an asyncio.Task on the REPL's own event loop with a rich.status spinner.

This lives at the app-adapter layer's call site, not inside any tool
handler -- ToolSpec.handler stays a plain synchronous function that calls
the AWS API and returns immediately (matching ec2_start_instances/
ec2_stop_instances' existing "return the transition state, don't block"
convention). poll_until is for a caller that explicitly wants to wait for
a terminal state afterward, with real cancellation and progress reporting.
"""
import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from agentic_core.tools.base import ToolResult


@dataclass
class PollProgress:
    attempt: int
    max_attempts: int
    elapsed_seconds: float
    last_state: Any


async def poll_until(
    describe_fn: Callable[[], Any],
    acceptor: Callable[[Any], bool],
    *,
    delay_seconds: float = 3.0,
    max_attempts: int = 40,
    cancel_check: Callable[[], bool] | None = None,
    on_progress: Callable[[PollProgress], None] | None = None,
) -> ToolResult:
    """Polls `describe_fn` (a blocking boto3 call, dispatched via
    asyncio.to_thread so it never stalls the caller's event loop) until
    `acceptor(state)` is True, `cancel_check()` is True, or max_attempts is
    exceeded.
    """
    elapsed = 0.0
    last_state: Any = None

    for attempt in range(1, max_attempts + 1):
        if cancel_check is not None and cancel_check():
            return ToolResult(
                success=False,
                error="Canceled by user",
                output={"canceled_by_user": True, "last_state": last_state},
            )

        last_state = await asyncio.to_thread(describe_fn)

        if on_progress is not None:
            on_progress(
                PollProgress(attempt=attempt, max_attempts=max_attempts, elapsed_seconds=elapsed, last_state=last_state)
            )

        if acceptor(last_state):
            return ToolResult(success=True, output={"final_state": last_state, "attempts": attempt})

        await asyncio.sleep(delay_seconds)
        elapsed += delay_seconds

    return ToolResult(
        success=False,
        error=f"Timed out waiting for the expected state after {max_attempts} attempts",
        output={"last_state": last_state},
    )
