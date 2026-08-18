"""Owns the OpenAI streaming tool-call argument accumulation (plan §11.3's
"one genuinely fiddly mechanic") so agent/loop.py never sees partial JSON.
Tool-call arguments arrive as string fragments indexed by position in the
tool_calls array and must be concatenated per index before being parsed,
only once finish_reason == "tool_calls" closes out the turn.
"""
import json
from dataclasses import dataclass, field


@dataclass
class AccumulatedToolCall:
    id: str = ""
    name: str = ""
    arguments_raw: str = ""

    def parsed_arguments(self) -> dict:
        return json.loads(self.arguments_raw) if self.arguments_raw else {}


@dataclass
class ToolCallAccumulator:
    _by_index: dict[int, AccumulatedToolCall] = field(default_factory=dict)

    def ingest(self, tool_call_deltas: list[dict]) -> None:
        for delta in tool_call_deltas:
            index = delta["index"]
            acc = self._by_index.setdefault(index, AccumulatedToolCall())
            if delta.get("id"):
                acc.id = delta["id"]
            function = delta.get("function") or {}
            if function.get("name"):
                acc.name = function["name"]
            if function.get("arguments"):
                acc.arguments_raw += function["arguments"]

    def finalize(self) -> list[AccumulatedToolCall]:
        return [self._by_index[i] for i in sorted(self._by_index)]
