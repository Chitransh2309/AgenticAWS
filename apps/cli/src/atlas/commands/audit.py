import json

import typer
from rich.markup import escape
from rich.table import Table

from atlas.rendering.console import console
from atlas.storage import conversations as store

app = typer.Typer(help="Show or export the local tool-call audit log.")


@app.command("show")
def show(limit: int = 50) -> None:
    rows = store.list_audit(limit=limit)
    if not rows:
        console.print("[dim]No audit entries yet.[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("Time")
    table.add_column("Tool")
    table.add_column("Status")
    table.add_column("Error")
    for row in rows:
        status_style = "green" if row["status"] == "succeeded" else "red"
        table.add_row(
            row["created_at"],
            escape(row["tool_name"]),
            f"[{status_style}]{row['status']}[/{status_style}]",
            escape(row["error"] or ""),
        )
    console.print(table)


@app.command("export")
def export(output: str = typer.Argument(..., help="Path to write a JSON export to")) -> None:
    rows = store.list_audit(limit=10_000)
    with open(output, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2, default=str)
    console.print(f"Wrote {len(rows)} entries to {escape(output)}")
