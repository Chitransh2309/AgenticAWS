from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCallProposal:
    id: str  # OpenAI-style call_... id
    tool_name: str
    arguments: dict[str, Any]
    requires_approval: bool
    always_approvable: bool


@dataclass
class ApprovalDecision:
    approved: bool
    reason: str | None = None


@dataclass
class TurnResult:
    final_content: str | None
    prompt_tokens: int
    completion_tokens: int
    canceled: bool = False
    new_messages: list[dict[str, Any]] = field(default_factory=list)
