"""input -> run_agent_turn() -> render (plan §12.1). The REPL is the CLI's
one and only driver of agentic_core -- no DB/SSE/Celery layer in between,
unlike the web adapter.
"""
from pathlib import Path

from agentic_core.agent.loop import run_agent_turn
from agentic_core.llm.client import MantleChatClient
from agentic_core.tools.base import ToolContext
from agentic_core.tools.fs_tools import register_fs_tools
from agentic_core.tools.project_source import LocalFileSource
from agentic_core.tools.registry import ToolRegistry, register_default_aws_tools
from botocore.exceptions import ClientError
from rich.markdown import Markdown
from rich.markup import escape

from atlas.approval.prompt import ReplApprovalGate
from atlas.config import settings as cfg
from atlas.credentials.resolver import ConnectionError_, build_tool_context
from atlas.events.sink import ReplEventSink
from atlas.rendering.console import console
from atlas.repl.session import build_session
from atlas.repl.slash_commands import SlashResult, dispatch
from atlas.storage import conversations as store

MODEL_ID = "openai.gpt-oss-120b"  # only target for now via Bedrock Mantle -- see /model


def _no_aws_client(service: str):
    raise ClientError(
        {"Error": {"Code": "NoConnection", "Message": "No AWS connection is attached to this session."}},
        "N/A",
    )


class ReplState:
    def __init__(self, conversation_id: str, connection_name: str | None, project_source: LocalFileSource):
        self.conversation_id = conversation_id
        self.connection_name = connection_name
        self.project_source = project_source
        # The raw AWS-side ToolContext (client/account_id/region), or None if
        # no connection has resolved -- kept separate from project_source,
        # which is always available in the CLI (plan §11.7) regardless of
        # whether an AWS connection exists.
        self.aws_ctx: ToolContext | None = None


def _print_history(conversation_id: str) -> None:
    display = store.list_display_messages(conversation_id)
    if not display:
        return
    console.print("[dim]-- resuming conversation, showing prior history --[/dim]\n")
    for m in display:
        who = "[bold]You[/bold]" if m["role"] == "user" else "[bold cyan]Atlas[/bold cyan]"
        console.print(who)
        console.print(Markdown(m["content"]))
    console.print("[dim]-- end of history --[/dim]\n")


def _resolve_ctx(connection_name: str | None):
    if not connection_name:
        return None
    conn = cfg.get_connection(connection_name)
    if conn is None:
        console.print(
            f"[yellow]Connection '{escape(connection_name)}' not found. "
            f"Run `atlas connect add {escape(connection_name)}` first.[/yellow]"
        )
        return None
    try:
        return build_tool_context(
            aws_profile=conn["aws_profile"],
            region=conn["region"],
            assume_role_arn=conn.get("assume_role_arn", ""),
        )
    except ConnectionError_ as exc:
        console.print(f"[red]Failed to resolve AWS connection '{escape(connection_name)}': {escape(exc.message)}[/red]")
        return None


async def run_repl(*, conversation_id: str | None = None, connection_name: str | None = None) -> None:
    llm_settings = cfg.get_llm_settings()
    if not llm_settings["api_key"]:
        console.print("[yellow]No Bedrock API key configured. Run `atlas llm set-key` first.[/yellow]")
        return

    connection_name = connection_name or cfg.get_default_connection() or None

    if conversation_id is None:
        conversation_id = store.create_conversation(connection_name=connection_name)
    else:
        conv = store.get_conversation(conversation_id)
        if conv is None:
            console.print(f"[red]No such conversation: {escape(conversation_id)}[/red]")
            return
        connection_name = connection_name or conv["connection_name"]
        _print_history(conversation_id)

    state = ReplState(conversation_id, connection_name, LocalFileSource(Path.cwd()))
    state.aws_ctx = _resolve_ctx(state.connection_name)

    llm = MantleChatClient(
        api_key=llm_settings["api_key"],
        base_url=f"https://bedrock-mantle.{llm_settings['region']}.api.aws/v1",
    )
    approvals = ReplApprovalGate()
    try:
        session = build_session()
    except Exception as exc:
        # prompt_toolkit needs a real console handle for interactive input --
        # this reliably fails under git-bash/mintty (no Win32 console screen
        # buffer attached to the child process) even though the terminal
        # otherwise looks ANSI-capable. A raw traceback here would be a bad
        # first impression; point the user at the known fix instead.
        console.print(f"[red]Couldn't start the interactive prompt: {escape(str(exc))}[/red]")
        console.print(
            "[yellow]If you're running under Git Bash/MSYS2 (mintty), this is a known limitation -- "
            "try Windows Terminal, cmd.exe, or native PowerShell instead, or run via `winpty atlas`.[/yellow]"
        )
        return

    console.print(
        f"[bold]Atlas[/bold] | conversation [dim]{escape(conversation_id)}[/dim]"
        + (f" | connection [dim]{escape(connection_name)}[/dim]" if connection_name else " | no AWS connection attached")
    )
    console.print("[dim]Type /help for commands, /exit to quit.[/dim]\n")

    while True:
        try:
            user_input = await session.prompt_async("> ")
        except (EOFError, KeyboardInterrupt):
            break

        if not user_input.strip():
            continue

        if user_input.startswith("/"):
            result = dispatch(user_input, state)
            if result is SlashResult.EXIT:
                break
            if result is SlashResult.RECONNECT:
                state.aws_ctx = _resolve_ctx(state.connection_name)
            continue

        store.append_message(conversation_id, "user", {"content": user_input})
        store.set_title_if_unset(conversation_id, user_input)

        # fs_tools (project read/write) is always available in the CLI --
        # the REPL's CWD always exists (plan §11.7) -- but AWS tools are only
        # offered when an account is actually connected. Otherwise the model
        # would try calling e.g. ec2_describe_instances, hit ctx.client() with
        # nothing behind it, and confusingly fail instead of telling the user
        # to connect an account (the same gap that showed up in the web
        # app's chat page).
        registry = ToolRegistry()
        register_fs_tools(registry)
        if state.aws_ctx is not None:
            register_default_aws_tools(registry)
            ctx = state.aws_ctx
            ctx.project_source = state.project_source
            messages = store.list_messages(conversation_id)
        else:
            ctx = ToolContext(client=_no_aws_client, account_id=None, region="", project_source=state.project_source)
            messages = [
                {
                    "role": "system",
                    "content": (
                        "No AWS connection is attached to this session, so no AWS tools are "
                        "available right now. If the user asks about their AWS account, tell "
                        "them to run `atlas connect add <name>` and `/connection <name>` first. "
                        "Project file tools (fs_glob/fs_read/fs_grep/fs_write) are still available."
                    ),
                },
                *store.list_messages(conversation_id),
            ]

        events = ReplEventSink(conversation_id)
        try:
            result = await run_agent_turn(
                messages=messages,
                registry=registry,
                ctx=ctx,
                model_id=MODEL_ID,
                llm=llm,
                events=events,
                approvals=approvals,
            )
        except KeyboardInterrupt:
            console.print("[yellow]Turn canceled.[/yellow]\n")
            continue
        except Exception as exc:
            console.print(f"[bold red]Agent turn failed:[/bold red] {escape(str(exc))}\n")
            continue

        for msg in result.new_messages:
            role = msg["role"]
            content_payload = {k: v for k, v in msg.items() if k != "role"}
            store.append_message(conversation_id, role, content_payload)

        console.print()
