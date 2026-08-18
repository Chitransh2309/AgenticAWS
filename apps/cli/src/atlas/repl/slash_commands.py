"""dict[str, Callable]-shaped dispatcher (plan §16): input starting with `/`
routes here; everything else goes to run_agent_turn.
"""
from enum import Enum, auto

from rich.markup import escape
from rich.table import Table

from atlas.rendering.console import console
from atlas.storage import conversations as store


class SlashResult(Enum):
    CONTINUE = auto()
    EXIT = auto()
    RECONNECT = auto()  # state.connection_name changed -- caller must rebuild its ToolContext


_HELP = """[bold]Commands[/bold]
  /help                 show this help
  /clear                clear the screen
  /connection <name>    show or switch the AWS connection for this session
  /model                show the active model
  /history              list recent conversations (atlas chat --resume <id> to reopen one)
  /exit                 quit
"""


def dispatch(raw: str, state) -> SlashResult:
    parts = raw.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in ("/exit", "/quit"):
        return SlashResult.EXIT

    if cmd == "/help":
        console.print(_HELP)
        return SlashResult.CONTINUE

    if cmd == "/clear":
        console.clear()
        return SlashResult.CONTINUE

    if cmd == "/connection":
        if not arg:
            console.print(f"Current connection: [bold]{escape(state.connection_name or '(none)')}[/bold]")
            return SlashResult.CONTINUE
        state.connection_name = arg
        console.print(f"Switched to connection [bold]{escape(arg)}[/bold]")
        return SlashResult.RECONNECT

    if cmd == "/model":
        console.print("Model: [bold]openai.gpt-oss-120b[/bold] (only target for now, via Bedrock Mantle)")
        return SlashResult.CONTINUE

    if cmd == "/history":
        rows = store.list_conversations()
        if not rows:
            console.print("[dim]No conversations yet.[/dim]")
            return SlashResult.CONTINUE
        table = Table(show_header=True, header_style="bold")
        table.add_column("Conversation ID", overflow="fold")
        table.add_column("Title")
        table.add_column("Connection")
        table.add_column("Updated")
        for row in rows:
            table.add_row(
                row["id"], escape(row["title"] or "(untitled)"), escape(row["connection_name"] or "-"), row["updated_at"]
            )
        console.print(table)
        return SlashResult.CONTINUE

    console.print(f"[yellow]Unknown command: {escape(cmd)}. Try /help.[/yellow]")
    return SlashResult.CONTINUE
