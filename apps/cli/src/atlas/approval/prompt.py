"""questionary-based ApprovalGate (plan §16) -- shares prompt_toolkit's
terminal driver with the REPL's own input, so there's no conflicting input
stack. "Always allow this session" is in-memory, session-scoped (plan §15)
-- cleared on exit, never persisted to config.toml, and never offered for
hardened-destructive tools (always_approvable=False always re-prompts
regardless of any session allowlist).
"""
import questionary
from agentic_core.agent.types import ApprovalDecision, ToolCallProposal

_ALWAYS_ALLOW_LABEL = "Approve — always allow this tool this session"


class ReplApprovalGate:
    def __init__(self) -> None:
        self._always_allowed: set[str] = set()

    async def request_approval(self, proposal: ToolCallProposal) -> ApprovalDecision:
        if proposal.tool_name in self._always_allowed:
            return ApprovalDecision(approved=True)

        choices = ["Approve", "Deny"]
        if proposal.always_approvable:
            choices.insert(1, _ALWAYS_ALLOW_LABEL)

        answer = await questionary.select("Approve this action?", choices=choices).ask_async()

        if answer is None or answer == "Deny":
            reason = await questionary.text("Reason (optional, Enter to skip):").ask_async()
            return ApprovalDecision(approved=False, reason=reason or None)

        if answer == _ALWAYS_ALLOW_LABEL:
            self._always_allowed.add(proposal.tool_name)

        return ApprovalDecision(approved=True)
