import boto3
import questionary
import typer
from rich.markup import escape
from rich.table import Table

from atlas.config import settings as cfg
from atlas.credentials.resolver import ConnectionError_, verify_connection, write_credentials_profile
from atlas.rendering.console import console

app = typer.Typer(help="Manage AWS connections (local profiles) used to execute AWS tool calls.")

_CREATE_NEW_PROFILE = "+ Create new profile (enter an access key directly, no AWS CLI needed)"


def _create_profile_interactively() -> str | None:
    existing = boto3.Session().available_profiles
    profile_name = questionary.text("New profile name:", default="default").ask()
    if not profile_name:
        return None

    if profile_name in existing:
        overwrite = questionary.confirm(
            f"Profile '{profile_name}' already exists in ~/.aws/credentials -- overwrite it?", default=False
        ).ask()
        if not overwrite:
            return None

    access_key_id = questionary.text("AWS Access Key ID:").ask()
    if not access_key_id:
        return None
    secret_access_key = questionary.password("AWS Secret Access Key:").ask()
    if not secret_access_key:
        return None
    session_token = questionary.text("Session token (optional -- only for temporary credentials):", default="").ask()

    path = write_credentials_profile(
        profile_name,
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        session_token=session_token or None,
    )
    console.print(f"[green]Wrote profile '{escape(profile_name)}' to {escape(str(path))}.[/green]")
    return profile_name


@app.command("add")
def add(name: str) -> None:
    """Interactive wizard: pick an existing profile (or create a new one directly), confirm
    region, optional assume-role ARN + MFA serial."""
    available = boto3.Session().available_profiles
    aws_profile = questionary.select("AWS profile:", choices=[*available, _CREATE_NEW_PROFILE]).ask()
    if aws_profile is None:
        raise typer.Exit(1)

    if aws_profile == _CREATE_NEW_PROFILE:
        aws_profile = _create_profile_interactively()
        if aws_profile is None:
            raise typer.Exit(1)

    region = questionary.text("Region:", default="us-east-1").ask()
    assume_role_arn = questionary.text("Assume-role ARN (optional, Enter to skip):", default="").ask()
    mfa_serial = questionary.text("MFA serial (optional, Enter to skip):", default="").ask()

    console.print("Verifying...")
    try:
        result = verify_connection(aws_profile=aws_profile, region=region, assume_role_arn=assume_role_arn)
    except ConnectionError_ as exc:
        console.print(f"[red]Verification failed: {escape(exc.message)}[/red]")
        raise typer.Exit(1) from exc

    cfg.set_connection(
        name, aws_profile=aws_profile, region=region, assume_role_arn=assume_role_arn, mfa_serial=mfa_serial
    )
    if not cfg.get_default_connection():
        cfg.set_default_connection(name)

    console.print(f"[green]Connected.[/green] Account: {escape(result['account_id'])} ({escape(result['arn'])})")


@app.command("list")
def list_() -> None:
    connections = cfg.list_connections()
    if not connections:
        console.print("[dim]No connections configured. Run `atlas connect add <name>`.[/dim]")
        return
    default = cfg.get_default_connection()
    table = Table(show_header=True, header_style="bold")
    table.add_column("Name")
    table.add_column("Profile")
    table.add_column("Region")
    table.add_column("Assume Role")
    table.add_column("Default")
    for name, conn in connections.items():
        # Table cells parse markup from plain strings same as console.print --
        # escape() so a profile/region/ARN containing "[" can't corrupt the row.
        table.add_row(
            escape(name),
            escape(conn.get("aws_profile", "")),
            escape(conn.get("region", "")),
            escape(conn.get("assume_role_arn", "") or "-"),
            "yes" if name == default else "",
        )
    console.print(table)


@app.command("use")
def use(name: str) -> None:
    if cfg.get_connection(name) is None:
        console.print(f"[red]No such connection: {escape(name)}[/red]")
        raise typer.Exit(1)
    cfg.set_default_connection(name)
    console.print(f"Default connection set to [bold]{escape(name)}[/bold]")


@app.command("remove")
def remove(name: str) -> None:
    if not cfg.remove_connection(name):
        console.print(f"[red]No such connection: {escape(name)}[/red]")
        raise typer.Exit(1)
    console.print(f"Removed connection [bold]{escape(name)}[/bold]")


@app.command("test")
def test(name: str) -> None:
    conn = cfg.get_connection(name)
    if conn is None:
        console.print(f"[red]No such connection: {escape(name)}[/red]")
        raise typer.Exit(1)
    try:
        result = verify_connection(
            aws_profile=conn["aws_profile"], region=conn["region"], assume_role_arn=conn.get("assume_role_arn", "")
        )
    except ConnectionError_ as exc:
        console.print(f"[red]Verification failed: {escape(exc.message)}[/red]")
        raise typer.Exit(1) from exc
    console.print(f"[green]OK.[/green] Account: {escape(result['account_id'])} ({escape(result['arn'])})")
