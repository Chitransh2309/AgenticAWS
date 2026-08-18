import tomlkit
import typer

from atlas.config import settings as cfg
from atlas.rendering.console import console

app = typer.Typer(help="Inspect ~/.atlas/config.toml.")


@app.command("path")
def path() -> None:
    console.print(str(cfg.CONFIG_PATH))


@app.command("show")
def show() -> None:
    doc = cfg.load_config()
    redacted = tomlkit.parse(tomlkit.dumps(doc))
    if "llm" in redacted and redacted["llm"].get("api_key"):
        redacted["llm"]["api_key"] = "***redacted***"
    # Raw TOML, not Rich markup -- a `[llm]` table header or a bracketed
    # value would otherwise be silently swallowed/mangled by the markup
    # parser (`[...]` is Rich's style-tag syntax).
    console.print(tomlkit.dumps(redacted), markup=False)


@app.command("set")
def set_(key: str, value: str) -> None:
    """Set a top-level key, e.g. `atlas config set default_connection sandbox`."""
    doc = cfg.load_config()
    doc[key] = value
    cfg.save_config(doc)
    console.print(f"{key} = {value}", markup=False)
