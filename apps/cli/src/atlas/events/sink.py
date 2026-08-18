"""CLI AgentEventSink implementation (plan §11.5): drives a rich Live display
directly -- only the final assistant text and tool-call rows persist to
local SQLite (storage/conversations.py); there's no DB/SSE/Celery layer to
write through, unlike the web adapter.
"""
from agentic_core.agent.types import ToolCallProposal
from agentic_core.tools.base import ToolResult
from rich.markup import escape

from atlas.rendering.console import console
from atlas.rendering.streaming import StreamingRenderer
from atlas.rendering.tool_cards import ToolCallCard
from atlas.storage import conversations as store


class ReplEventSink:
    def __init__(self, conversation_id: str):
        self.conversation_id = conversation_id
        self._streaming = StreamingRenderer()
        self._current_card: ToolCallCard | None = None
        self.last_final_content: str | None = None

    async def on_token(self, delta: str) -> None:
        self._streaming.feed(delta)

    async def on_tool_call_proposed(self, proposal: ToolCallProposal) -> None:
        self._streaming.finish()  # flush any narration the model gave before proposing the call
        self._current_card = ToolCallCard(proposal.tool_name, proposal.arguments)
        self._current_card.start()

    async def on_tool_result(self, tool_call_id: str, result: ToolResult) -> None:
        if self._current_card is not None:
            summary = _summarize(result)
            self._current_card.finish(success=result.success, summary=summary)
            store.record_audit(
                conversation_id=self.conversation_id,
                tool_name=self._current_card.tool_name,
                tool_input=self._current_card.arguments,
                status="succeeded" if result.success else "failed",
                result=result.output,
                error=result.error,
            )
            self._current_card = None

    async def on_error(self, message: str) -> None:
        self._streaming.abort()
        console.print(f"[bold red]Error:[/bold red] {escape(message)}")

    async def on_done(self, final_content: str | None) -> None:
        self._streaming.finish()
        self.last_final_content = final_content


def _summarize(result: ToolResult) -> str:
    if result.success:
        if isinstance(result.output, dict) and "instances" in result.output:
            count = len(result.output["instances"])
            return f"done ({count} instance{'s' if count != 1 else ''})"
        return "done"
    return f"failed: {result.error}"
