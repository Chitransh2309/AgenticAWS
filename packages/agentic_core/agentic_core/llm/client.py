"""Wraps the openai SDK pointed at Bedrock's Mantle endpoint (plan §4, §11.3).

A single long-term bearer-token credential — no boto3/SigV4 involved here,
and unrelated to sts_service.py's AssumeRole credentials for AWS tool
execution. Kept behind the narrow LLMClient protocol below so tests can
inject a FakeLLMClient with scripted chunk sequences instead of a real
model call (plan §9).

`api_key`/`base_url` are required constructor args, not settings lookups --
this module is shared by both apps/api and the Atlas CLI (plan §11.7), each
of which sources its own region + Bedrock API key from a completely
different place (FastAPI settings vs. ~/.atlas/config.toml).
"""
from collections.abc import AsyncIterator
from typing import Any, Protocol

from openai import AsyncOpenAI


class ChatStreamChunk:
    __slots__ = ("content_delta", "tool_call_deltas", "finish_reason", "usage")

    def __init__(
        self,
        content_delta: str | None = None,
        tool_call_deltas: list[dict] | None = None,
        finish_reason: str | None = None,
        usage: dict[str, Any] | None = None,
    ):
        self.content_delta = content_delta
        self.tool_call_deltas = tool_call_deltas or []
        self.finish_reason = finish_reason
        self.usage = usage


class LLMClient(Protocol):
    def chat_stream(
        self, *, model: str, messages: list[dict], tools: list[dict]
    ) -> AsyncIterator[ChatStreamChunk]: ...


class MantleChatClient:
    def __init__(self, *, api_key: str, base_url: str) -> None:
        self._client = AsyncOpenAI(base_url=base_url, api_key=api_key)

    async def chat_stream(
        self, *, model: str, messages: list[dict], tools: list[dict]
    ) -> AsyncIterator[ChatStreamChunk]:
        stream = await self._client.chat.completions.create(
            model=model,
            messages=messages,
            tools=tools or None,
            stream=True,
            # OpenAI's streaming API omits usage entirely unless explicitly
            # requested -- without this, every chunk.usage is None and
            # credit deduction (plan §5A) never has any tokens to bill.
            stream_options={"include_usage": True},
        )
        async for chunk in stream:
            choice = chunk.choices[0] if chunk.choices else None
            delta = choice.delta if choice else None
            yield ChatStreamChunk(
                content_delta=getattr(delta, "content", None) if delta else None,
                tool_call_deltas=(
                    [tc.model_dump() for tc in delta.tool_calls] if delta and delta.tool_calls else []
                ),
                finish_reason=choice.finish_reason if choice else None,
                usage=chunk.usage.model_dump() if getattr(chunk, "usage", None) else None,
            )
