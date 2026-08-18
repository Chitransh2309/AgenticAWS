import asyncio
import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from agentic_core.agent.loop import run_agent_turn
from agentic_core.llm.client import MantleChatClient
from agentic_core.tools.base import ToolContext
from agentic_core.tools.registry import ToolRegistry, build_default_registry

from app.agent.approval_gate import SSEApprovalGate
from app.agent.event_sink import SSEEventSink, get_redis_pubsub
from app.aws import sts_service
from app.core import credits
from app.core.config import settings
from app.core.deps import get_current_user, get_current_user_sse, get_db
from app.db.base import SessionLocal
from app.db.models.approval import Approval
from app.db.models.aws_account import AwsAccount
from app.db.models.conversation import Conversation
from app.db.models.message import Message
from app.db.models.tool_call import ToolCall
from app.db.models.user import User
from app.schemas.approvals import PendingApprovalResponse
from app.schemas.conversations import (
    ConversationCreateRequest,
    ConversationResponse,
    MessageCreateRequest,
    MessageResponse,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])

# asyncio only weakly tracks fire-and-forget tasks; keep a strong reference
# so a turn in progress can't be garbage-collected mid-execution.
_background_tasks: set[asyncio.Task] = set()


def _get_owned_conversation(db: Session, conversation_id: uuid.UUID, user: User) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return conversation


@router.post("", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Conversation:
    conversation = Conversation(
        id=uuid.uuid4(),
        user_id=current_user.id,
        aws_account_id=payload.aws_account_id,
        title=payload.title,
        status="active",
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


@router.get("", response_model=list[ConversationResponse])
def list_conversations(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[Conversation]:
    return db.query(Conversation).filter(Conversation.user_id == current_user.id).all()


@router.get("/{conversation_id}/messages", response_model=list[MessageResponse])
def list_messages(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Message]:
    _get_owned_conversation(db, conversation_id, current_user)
    return (
        db.query(Message)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.created_at)
        .all()
    )


@router.get("/{conversation_id}", response_model=ConversationResponse)
def get_conversation(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Conversation:
    return _get_owned_conversation(db, conversation_id, current_user)


@router.get("/{conversation_id}/pending-approval", response_model=PendingApprovalResponse | None)
def get_pending_approval(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PendingApprovalResponse | None:
    """Lets the chat page rehydrate an in-flight approval card on load/reconnect
    -- previously the card only ever appeared from the live SSE
    `approval_required` event, so a page refresh or dropped stream while a
    tool call was awaiting approval made it silently unreachable from the
    chat UI (the turn was still correctly blocked server-side; the user just
    had no visible way to decide it without knowing to visit /approvals)."""
    _get_owned_conversation(db, conversation_id, current_user)

    row = (
        db.query(Approval, ToolCall)
        .join(ToolCall, Approval.tool_call_id == ToolCall.id)
        .filter(ToolCall.conversation_id == conversation_id, Approval.status == "pending")
        .first()
    )
    if row is None:
        return None
    approval, tool_call = row
    return PendingApprovalResponse(
        approval_id=approval.id,
        tool_call_id=tool_call.id,
        tool_name=tool_call.tool_name,
        arguments=tool_call.tool_input,
    )


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    conversation = _get_owned_conversation(db, conversation_id, current_user)
    db.delete(conversation)
    db.commit()


def _to_openai_message(message: Message) -> dict:
    content = message.content or {}
    if message.role == "tool":
        return {"role": "tool", "tool_call_id": content.get("tool_call_id"), "content": content.get("content")}
    if message.role == "assistant" and content.get("tool_calls"):
        return {"role": "assistant", "content": content.get("content"), "tool_calls": content["tool_calls"]}
    return {"role": message.role, "content": content.get("content")}


@router.post("/{conversation_id}/messages", response_model=MessageResponse, status_code=status.HTTP_202_ACCEPTED)
async def post_message(
    conversation_id: uuid.UUID,
    payload: MessageCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Message:
    conversation = _get_owned_conversation(db, conversation_id, current_user)

    if not credits.has_credits(current_user):
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, "Insufficient credits")

    user_message = Message(id=uuid.uuid4(), conversation_id=conversation.id, role="user", content={"content": payload.content})
    db.add(user_message)
    db.commit()
    db.refresh(user_message)

    task = asyncio.create_task(_run_turn_background(conversation.id, current_user.id))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return user_message


async def _run_turn_background(conversation_id: uuid.UUID, user_id: uuid.UUID) -> None:
    db = SessionLocal()
    try:
        conversation = db.get(Conversation, conversation_id)
        user = db.get(User, user_id)
        history = (
            db.query(Message).filter(Message.conversation_id == conversation_id).order_by(Message.created_at).all()
        )
        openai_messages = [_to_openai_message(m) for m in history]

        registry = ToolRegistry()
        ctx: ToolContext | None = None
        if conversation.aws_account_id:
            # Only build the AWS tool registry -- and so only offer AWS tools
            # to the model -- when this conversation actually has an account
            # attached. Otherwise the model would still try calling e.g.
            # ec2_describe_instances, hit ctx.client() on a None ctx, and
            # confusingly tell the user "the client object is missing"
            # instead of "connect an AWS account to this conversation first".
            registry = build_default_registry()
            account = db.get(AwsAccount, conversation.aws_account_id)

            def _tool_client(service: str):
                try:
                    return sts_service.get_boto3_client(
                        service,
                        connection_id=account.id,
                        role_arn=account.role_arn_encrypted,
                        external_id=account.external_id_encrypted,
                        region=account.region_default,
                    )
                except sts_service.ConnectionVerificationError as exc:
                    # The role/trust-policy that passed initial verify_connection()
                    # no longer works (e.g. the user deleted the IAM role or stack
                    # in their AWS console since connecting) -- flip the connection
                    # to `error` here too, not just at initial verify, so /connections
                    # surfaces "reconnect" instead of every subsequent tool call
                    # failing with an opaque AssumeRole error.
                    account.status = "error"
                    account.last_error = exc.message
                    db.add(account)
                    db.commit()
                    raise sts_service.ConnectionVerificationError(
                        f"AWS connection '{account.alias}' needs to be reconnected ({exc.message}). "
                        "Go to Connections and verify it again."
                    ) from exc

            ctx = ToolContext(
                client=_tool_client,
                account_id=account.aws_account_id,
                region=account.region_default,
            )
        else:
            openai_messages.insert(
                0,
                {
                    "role": "system",
                    "content": (
                        "No AWS account is attached to this conversation, so no AWS tools are "
                        "available right now. If the user asks about their AWS account, tell them "
                        "to start a new chat and select a verified connection from the dropdown "
                        "(or connect one on the Connections page first)."
                    ),
                },
            )

        events = SSEEventSink(db, conversation_id, conversation.aws_account_id, user_id)
        approvals = SSEApprovalGate(db, conversation_id, user_id)
        llm = MantleChatClient(api_key=settings.BEDROCK_API_KEY, base_url=settings.LLM_MANTLE_BASE_URL)

        try:
            result = await run_agent_turn(
                messages=openai_messages,
                registry=registry,
                ctx=ctx,
                model_id=settings.LLM_MODEL_ID,
                llm=llm,
                events=events,
                approvals=approvals,
            )
        except Exception as exc:
            await events.on_error(f"Agent turn failed: {exc}")
            return

        last_assistant_message_id = None
        for msg in result.new_messages:
            role = msg["role"]
            content_payload = {k: v for k, v in msg.items() if k != "role"}
            db_message = Message(id=uuid.uuid4(), conversation_id=conversation_id, role=role, content=content_payload)
            db.add(db_message)
            db.flush()
            if role == "assistant" and "tool_calls" not in msg:
                last_assistant_message_id = db_message.id
        db.commit()

        if (result.prompt_tokens or result.completion_tokens) and last_assistant_message_id:
            last_message = db.get(Message, last_assistant_message_id)
            last_message.token_usage = {
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": result.completion_tokens,
            }
            db.add(last_message)
            credits.deduct_for_usage(
                db,
                user,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                message_id=last_message.id,
            )
            db.commit()
    finally:
        db.close()


@router.get("/{conversation_id}/stream")
async def stream_conversation(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user_sse),
    db: Session = Depends(get_db),
):
    _get_owned_conversation(db, conversation_id, current_user)

    async def event_generator():
        pubsub = get_redis_pubsub()
        channel = f"conversation:{conversation_id}"
        await pubsub.subscribe(channel)
        try:
            while True:
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=30)
                if message is not None:
                    payload = json.loads(message["data"])
                    yield {"event": payload["event"], "data": json.dumps(payload["data"])}
                    if payload["event"] in ("done", "error"):
                        break
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.aclose()

    return EventSourceResponse(event_generator())
