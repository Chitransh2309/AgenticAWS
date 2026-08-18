import asyncio
import sys

# Safety net for legacy Windows console codepages (e.g. cp1252) that can't
# encode the handful of Unicode symbols anywhere in this app or in an AWS
# error message the model happens to echo back -- without this, Rich raises
# UnicodeEncodeError and crashes the whole process instead of degrading.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(errors="replace")
        except Exception:
            pass

import typer

from atlas.commands import audit as audit_cmd
from atlas.commands import config as config_cmd
from atlas.commands import connect as connect_cmd
from atlas.commands import llm as llm_cmd
from atlas.commands import profiles as profiles_cmd
from atlas.repl.loop import run_repl

app = typer.Typer(help="Atlas -- chat with your AWS account from the terminal.")

app.add_typer(connect_cmd.app, name="connect")
app.add_typer(llm_cmd.app, name="llm")
app.add_typer(config_cmd.app, name="config")
app.add_typer(audit_cmd.app, name="audit")
app.add_typer(profiles_cmd.app, name="profiles")


@app.command()
def chat(
    connection: str = typer.Option(None, "--connection", "-c", help="AWS connection name to use for this session"),
    resume: str = typer.Option(None, "--resume", "-r", help="Resume an existing conversation by id"),
) -> None:
    """Start (or resume) an interactive chat session -- also the default command."""
    asyncio.run(run_repl(conversation_id=resume, connection_name=connection))


@app.callback(invoke_without_command=True)
def main(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        asyncio.run(run_repl())


if __name__ == "__main__":
    app()
