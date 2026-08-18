import boto3
import typer
from rich.markup import escape
from rich.table import Table

from atlas.rendering.console import console

app = typer.Typer(help="List local AWS CLI profiles (from ~/.aws/credentials and ~/.aws/config).")


@app.callback(invoke_without_command=True)
def profiles() -> None:
    available = boto3.Session().available_profiles
    if not available:
        console.print("[yellow]No AWS profiles found in ~/.aws/credentials or ~/.aws/config.[/yellow]")
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("Profile")
    for name in available:
        table.add_row(escape(name))
    console.print(table)
