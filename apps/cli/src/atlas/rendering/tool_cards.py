"""Compact tool-call cards (plan §16): one continuous line per tool call
-- proposed, then a spinner suffix while executing, then replaced in place
with a result line. No scrolling noise of separate log entries per phase.
"""
import json

from rich.markup import escape
from rich.status import Status

from atlas.rendering.console import console


def format_call(tool_name: str, arguments: dict) -> str:
    # Tool arguments are model/user-derived (e.g. instance_ids: ["i-0123"])
    # and would otherwise be parsed as Rich markup -- a literal "[" in a
    # JSON-encoded list breaks (or silently swallows) the whole line.
    args = ", ".join(f"{escape(k)}={escape(json.dumps(v))}" for k, v in arguments.items())
    return f"[bold cyan]->[/bold cyan] {escape(tool_name)}({args})"


class ToolCallCard:
    def __init__(self, tool_name: str, arguments: dict):
        self.tool_name = tool_name
        self.arguments = arguments
        self._status: Status | None = None

    def start(self) -> None:
        console.print(format_call(self.tool_name, self.arguments))
        self._status = console.status("[dim]running...[/dim]", spinner="dots")
        self._status.start()

    def finish(self, *, success: bool, summary: str) -> None:
        if self._status is not None:
            self._status.stop()
            self._status = None
        icon = "[bold green]OK[/bold green]" if success else "[bold red]FAIL[/bold red]"
        console.print(f"{icon} {escape(summary)}")
