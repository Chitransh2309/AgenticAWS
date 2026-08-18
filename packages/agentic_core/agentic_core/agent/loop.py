import json

from agentic_core.agent.prompts import SYSTEM_PROMPT
from agentic_core.agent.types import ToolCallProposal, TurnResult
from agentic_core.interfaces import AgentEventSink, ApprovalGate
from agentic_core.llm.client import LLMClient
from agentic_core.llm.streaming import ToolCallAccumulator
from agentic_core.tools.base import ToolContext, ToolResult
from agentic_core.tools.registry import ToolRegistry

MAX_TOOL_ITERATIONS = 30  # generous headroom for real multi-step deployment
# flows (fs_glob -> fs_read -> eb_create_application -> eb_deploy_from_directory
# -> eb_create_environment -> eb_describe_environments -> S3 bucket/upload/
# static-hosting -> fs_write can easily be 10-15+ individual tool calls) --
# still bounds a genuinely runaway/repeating tool-call loop, just not at a
# threshold a legitimate task could hit. Was 8, sized for the original
# 3-tool EC2-only Phase 1 scope, never revisited as the tool surface grew.


async def run_agent_turn(
    *,
    messages: list[dict],
    registry: ToolRegistry,
    ctx: ToolContext,
    model_id: str,
    llm: LLMClient,
    events: AgentEventSink,
    approvals: ApprovalGate,
) -> TurnResult:
    conversation = [{"role": "system", "content": SYSTEM_PROMPT}, *messages]
    # Everything appended to `conversation` beyond the input `messages` this
    # call — the caller persists these as DB rows so a later turn in the same
    # conversation can reconstruct full history (tool calls/results included,
    # not just the final text answer).
    new_messages: list[dict] = []
    tools_config = registry.build_openai_tool_config()

    total_prompt_tokens = 0
    total_completion_tokens = 0

    def _append(message: dict) -> None:
        conversation.append(message)
        new_messages.append(message)

    for _ in range(MAX_TOOL_ITERATIONS):
        accumulator = ToolCallAccumulator()
        content_parts: list[str] = []
        finish_reason = None

        async for chunk in llm.chat_stream(model=model_id, messages=conversation, tools=tools_config):
            if chunk.content_delta:
                content_parts.append(chunk.content_delta)
                await events.on_token(chunk.content_delta)
            if chunk.tool_call_deltas:
                accumulator.ingest(chunk.tool_call_deltas)
            if chunk.finish_reason:
                finish_reason = chunk.finish_reason
            if chunk.usage:
                total_prompt_tokens += chunk.usage.get("prompt_tokens", 0)
                total_completion_tokens += chunk.usage.get("completion_tokens", 0)

        final_content = "".join(content_parts) or None

        if finish_reason != "tool_calls":
            new_messages.append({"role": "assistant", "content": final_content})
            await events.on_done(final_content)
            return TurnResult(
                final_content=final_content,
                prompt_tokens=total_prompt_tokens,
                completion_tokens=total_completion_tokens,
                new_messages=new_messages,
            )

        tool_calls = accumulator.finalize()
        assistant_tool_calls = [
            {"id": tc.id, "type": "function", "function": {"name": tc.name, "arguments": tc.arguments_raw}}
            for tc in tool_calls
        ]
        _append({"role": "assistant", "content": final_content, "tool_calls": assistant_tool_calls})

        for tc in tool_calls:
            if tc.name not in registry:
                _append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps({"error": f"Unknown tool {tc.name}"})})
                continue

            spec = registry.get(tc.name)
            try:
                arguments = tc.parsed_arguments()
                params = spec.input_model(**arguments)
            except Exception as exc:
                await events.on_error(f"Invalid arguments for {tc.name}: {exc}")
                _append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps({"error": str(exc)})})
                continue

            always_approvable = (
                spec.always_approvable(params) if callable(spec.always_approvable) else spec.always_approvable
            )
            proposal = ToolCallProposal(
                id=tc.id,
                tool_name=tc.name,
                arguments=arguments,
                requires_approval=spec.requires_approval,
                always_approvable=always_approvable,
            )
            await events.on_tool_call_proposed(proposal)

            if spec.requires_approval:
                decision = await approvals.request_approval(proposal)
                if not decision.approved:
                    result = ToolResult(success=False, error=decision.reason or "Denied by user")
                    await events.on_tool_result(tc.id, result)
                    _append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps({"error": result.error})})
                    continue

            try:
                result = spec.handler(ctx, params)
            except Exception as exc:
                # Covers ctx.client(...) failures (e.g. the AWS connection's IAM
                # role no longer exists/assumable) as well as any other handler
                # crash -- surfaced to the model as an ordinary failed tool
                # result (and thus a normal `failed` audit-log row via
                # events.on_tool_result) instead of aborting the whole turn.
                result = ToolResult(success=False, error=str(exc))
            await events.on_tool_result(tc.id, result)
            _append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(result.output if result.success else {"error": result.error}),
                }
            )

    await events.on_error("Exceeded max tool iterations for this turn")
    return TurnResult(
        final_content=None,
        prompt_tokens=total_prompt_tokens,
        completion_tokens=total_completion_tokens,
        canceled=True,
        new_messages=new_messages,
    )
