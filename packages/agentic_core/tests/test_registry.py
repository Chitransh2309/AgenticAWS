import json

import boto3
from moto import mock_aws

from agentic_core.agent.loop import run_agent_turn
from agentic_core.agent.types import ApprovalDecision
from agentic_core.llm.client import ChatStreamChunk
from agentic_core.tools.base import ToolContext
from agentic_core.tools.registry import build_default_registry


def test_build_default_registry_includes_every_family():
    registry = build_default_registry()
    names = {spec.name for spec in registry.all()}
    for prefix in ("ec2_", "s3_", "lambda_", "cloudwatch_", "eb_", "rds_", "iam_", "billing_", "ecs_", "eks_"):
        assert any(n.startswith(prefix) for n in names), f"no tools registered for {prefix}"


def test_registry_tool_config_is_json_serializable():
    registry = build_default_registry()
    config = registry.build_openai_tool_config()
    json.dumps(config)  # raises if any input_model's schema isn't serializable
    assert all(entry["type"] == "function" for entry in config)


class _FakeLLM:
    def __init__(self, turns):
        self.turns = turns
        self.i = 0

    async def chat_stream(self, *, model, messages, tools):
        turn = self.turns[self.i]
        self.i += 1
        for chunk in turn:
            yield chunk


class _RecordingSink:
    def __init__(self):
        self.proposals = []

    async def on_token(self, delta):
        pass

    async def on_tool_call_proposed(self, proposal):
        self.proposals.append(proposal)

    async def on_tool_result(self, tool_call_id, result):
        pass

    async def on_error(self, message):
        raise AssertionError(f"unexpected agent error: {message}")

    async def on_done(self, content):
        pass


class _AutoApprove:
    async def request_approval(self, proposal):
        return ApprovalDecision(approved=True)


async def test_conditional_always_approvable_resolves_through_real_agent_loop():
    """ToolSpec.always_approvable can be a per-call callable (plan §11.4.2's
    generalized public-exposure rule) -- confirm run_agent_turn resolves it
    against the actual parsed arguments, not just that the raw function
    works in isolation.

    Uses `with mock_aws():` rather than the @mock_aws decorator -- the
    decorator form doesn't compose with pytest-asyncio (it wraps the
    coroutine function so pytest-asyncio no longer recognizes it as async
    and never awaits it).
    """
    with mock_aws():
        ctx = ToolContext(
            client=lambda s: boto3.client(s, region_name="us-east-1"), account_id="123", region="us-east-1"
        )
        registry = build_default_registry()
        sink = _RecordingSink()

        proposal_chunk_1 = ChatStreamChunk(
            tool_call_deltas=[
                {
                    "index": 0,
                    "id": "call_1",
                    "function": {"name": "ec2_authorize_security_group_ingress", "arguments": ""},
                }
            ]
        )
        proposal_chunk_2 = ChatStreamChunk(
            tool_call_deltas=[
                {
                    "index": 0,
                    "function": {
                        "arguments": json.dumps({"security_group_id": "sg-123", "port": 80, "cidr": "0.0.0.0/0"})
                    },
                }
            ]
        )
        finish_chunk = ChatStreamChunk(finish_reason="tool_calls", usage={"prompt_tokens": 1, "completion_tokens": 1})
        done_chunk = ChatStreamChunk(
            content_delta="done", finish_reason="stop", usage={"prompt_tokens": 1, "completion_tokens": 1}
        )

        await run_agent_turn(
            messages=[{"role": "user", "content": "open port 80 to the world"}],
            registry=registry,
            ctx=ctx,
            model_id="x",
            llm=_FakeLLM([[proposal_chunk_1, proposal_chunk_2, finish_chunk], [done_chunk]]),
            events=sink,
            approvals=_AutoApprove(),
        )

        assert len(sink.proposals) == 1
        assert sink.proposals[0].always_approvable is False
