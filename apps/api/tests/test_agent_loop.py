import boto3
from moto import mock_aws

from agentic_core.agent.loop import run_agent_turn
from agentic_core.agent.types import ApprovalDecision
from agentic_core.llm.client import ChatStreamChunk
from agentic_core.tools.base import ToolContext
from agentic_core.tools.registry import build_default_registry


class FakeLLMClient:
    """Scripted tool-call/text sequences (plan §9) — exercises the agent
    loop's control flow with no real model call."""

    def __init__(self, turns: list[list[ChatStreamChunk]]):
        self._turns = turns
        self._call_count = 0

    async def chat_stream(self, *, model, messages, tools):
        chunks = self._turns[self._call_count]
        self._call_count += 1
        for chunk in chunks:
            yield chunk


class RecordingEventSink:
    def __init__(self):
        self.tokens: list[str] = []
        self.proposals = []
        self.results = []
        self.errors: list[str] = []
        self.done_content = None

    async def on_token(self, delta):
        self.tokens.append(delta)

    async def on_tool_call_proposed(self, proposal):
        self.proposals.append(proposal)

    async def on_tool_result(self, tool_call_id, result):
        self.results.append((tool_call_id, result))

    async def on_error(self, message):
        self.errors.append(message)

    async def on_done(self, final_content):
        self.done_content = final_content


class AutoApproveGate:
    async def request_approval(self, proposal):
        return ApprovalDecision(approved=True)


class AutoDenyGate:
    async def request_approval(self, proposal):
        return ApprovalDecision(approved=False, reason="not now")


def _tool_call_chunk(index, id_=None, name=None, arguments=None, finish_reason=None, usage=None):
    delta = {}
    if id_ or name or arguments is not None:
        delta = {"index": index, "id": id_, "function": {"name": name, "arguments": arguments}}
    return ChatStreamChunk(tool_call_deltas=[delta] if delta else [], finish_reason=finish_reason, usage=usage)


async def test_agent_loop_executes_readonly_tool_then_answers():
    with mock_aws():
        ec2 = boto3.client("ec2", region_name="us-east-1")
        instance_id = ec2.run_instances(ImageId="ami-12345678", MinCount=1, MaxCount=1, InstanceType="t3.micro")[
            "Instances"
        ][0]["InstanceId"]

        registry = build_default_registry()
        ctx = ToolContext(
            client=lambda service: boto3.client(service, region_name="us-east-1"),
            account_id="123",
            region="us-east-1",
        )

        turn_1 = [
            _tool_call_chunk(0, id_="call_abc", name="ec2_describe_instances", arguments=""),
            _tool_call_chunk(0, arguments=f'{{"instance_ids": ["{instance_id}"]}}'),
            ChatStreamChunk(finish_reason="tool_calls", usage={"prompt_tokens": 50, "completion_tokens": 10}),
        ]
        turn_2 = [
            ChatStreamChunk(content_delta="Instance is running."),
            ChatStreamChunk(finish_reason="stop", usage={"prompt_tokens": 60, "completion_tokens": 8}),
        ]
        events = RecordingEventSink()

        result = await run_agent_turn(
            messages=[{"role": "user", "content": "is it running?"}],
            registry=registry,
            ctx=ctx,
            model_id="openai.gpt-oss-120b",
            llm=FakeLLMClient([turn_1, turn_2]),
            events=events,
            approvals=AutoApproveGate(),
        )

        assert result.final_content == "Instance is running."
        assert result.prompt_tokens == 110
        assert result.completion_tokens == 18
        assert len(events.proposals) == 1
        assert events.proposals[0].tool_name == "ec2_describe_instances"
        assert events.proposals[0].requires_approval is False
        assert len(events.results) == 1
        assert events.results[0][1].success is True


async def test_agent_loop_denied_approval_stops_mutation():
    with mock_aws():
        ec2 = boto3.client("ec2", region_name="us-east-1")
        instance_id = ec2.run_instances(ImageId="ami-12345678", MinCount=1, MaxCount=1, InstanceType="t3.micro")[
            "Instances"
        ][0]["InstanceId"]

        registry = build_default_registry()
        ctx = ToolContext(
            client=lambda service: boto3.client(service, region_name="us-east-1"),
            account_id="123",
            region="us-east-1",
        )

        turn_1 = [
            _tool_call_chunk(
                0, id_="call_stop", name="ec2_stop_instances", arguments=f'{{"instance_ids": ["{instance_id}"]}}'
            ),
            ChatStreamChunk(finish_reason="tool_calls", usage={"prompt_tokens": 40, "completion_tokens": 5}),
        ]
        turn_2 = [
            ChatStreamChunk(content_delta="Okay, I won't stop it."),
            ChatStreamChunk(finish_reason="stop", usage={"prompt_tokens": 45, "completion_tokens": 6}),
        ]
        events = RecordingEventSink()

        result = await run_agent_turn(
            messages=[{"role": "user", "content": "stop it"}],
            registry=registry,
            ctx=ctx,
            model_id="openai.gpt-oss-120b",
            llm=FakeLLMClient([turn_1, turn_2]),
            events=events,
            approvals=AutoDenyGate(),
        )

        assert result.final_content == "Okay, I won't stop it."
        assert events.proposals[0].tool_name == "ec2_stop_instances"
        assert events.proposals[0].requires_approval is True
        assert events.results[0][1].success is False
        # instance must still be running -- the denied stop never executed
        state = ec2.describe_instances(InstanceIds=[instance_id])["Reservations"][0]["Instances"][0]["State"]["Name"]
        assert state == "running"
