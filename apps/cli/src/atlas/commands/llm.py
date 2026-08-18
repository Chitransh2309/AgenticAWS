import asyncio

import questionary
import typer
from agentic_core.llm.client import MantleChatClient
from rich.markup import escape

from atlas.config import settings as cfg
from atlas.rendering.console import console

app = typer.Typer(help="Configure the Bedrock API key / Mantle model used for the chat itself.")


@app.command("set-key")
def set_key() -> None:
    api_key = questionary.password("Bedrock API key:").ask()
    if not api_key:
        raise typer.Exit(1)
    cfg.set_llm_api_key(api_key)
    console.print("[green]Saved.[/green] (Run `atlas llm test` to confirm it works.)")


@app.command("show")
def show() -> None:
    settings = cfg.get_llm_settings()
    redacted = (settings["api_key"][:4] + "...") if settings["api_key"] else "(not set)"
    console.print(f"model:   {escape(settings['model'])}")
    console.print(f"region:  {escape(settings['region'])}")
    console.print(f"api_key: {redacted}")


@app.command("test")
def test() -> None:
    settings = cfg.get_llm_settings()
    if not settings["api_key"]:
        console.print("[red]No API key configured. Run `atlas llm set-key` first.[/red]")
        raise typer.Exit(1)

    async def _test() -> str:
        client = MantleChatClient(
            api_key=settings["api_key"], base_url=f"https://bedrock-mantle.{settings['region']}.api.aws/v1"
        )
        content = ""
        async for chunk in client.chat_stream(
            model=settings["model"], messages=[{"role": "user", "content": "Reply with just: ok"}], tools=[]
        ):
            if chunk.content_delta:
                content += chunk.content_delta
        return content

    console.print("Testing Mantle connection...")
    try:
        content = asyncio.run(_test())
    except Exception as exc:
        console.print(f"[red]Failed: {escape(str(exc))}[/red]")
        raise typer.Exit(1) from exc
    console.print(f"[green]OK.[/green] Model replied: {escape(repr(content.strip()))}")
