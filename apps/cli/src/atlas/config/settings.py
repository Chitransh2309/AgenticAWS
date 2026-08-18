"""~/.atlas/config.toml (plan §12.3) -- deliberately mirrors Claude Code's own
~/.claude convention over an XDG-correct platformdirs location.

Two entirely independent credential blocks live in this one file:
[llm] authenticates the model call via Bedrock Mantle; [connections.*]
authenticates AWS tool execution via a local boto3 profile. A user could
point these at different AWS accounts/regions with no conflict.
"""
import os
from pathlib import Path

import tomlkit

ATLAS_HOME = Path(os.environ.get("ATLAS_HOME", Path.home() / ".atlas"))
CONFIG_PATH = ATLAS_HOME / "config.toml"
HISTORY_PATH = ATLAS_HOME / "history"
DB_PATH = ATLAS_HOME / "atlas.db"
LOG_DIR = ATLAS_HOME / "logs"

_DEFAULT_TOML = """default_connection = ""

[llm]
provider = "bedrock-mantle"
model    = "openai.gpt-oss-120b"
region   = "ap-south-1"
api_key  = ""
"""


def ensure_atlas_home() -> None:
    ATLAS_HOME.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(_DEFAULT_TOML, encoding="utf-8")


def load_config() -> tomlkit.TOMLDocument:
    ensure_atlas_home()
    return tomlkit.parse(CONFIG_PATH.read_text(encoding="utf-8"))


def save_config(doc: tomlkit.TOMLDocument) -> None:
    ensure_atlas_home()
    CONFIG_PATH.write_text(tomlkit.dumps(doc), encoding="utf-8")


def get_llm_settings() -> dict:
    doc = load_config()
    llm = doc.get("llm", {})
    return {
        "model": llm.get("model", "openai.gpt-oss-120b"),
        "region": llm.get("region", "ap-south-1"),
        # long-term Bedrock API key can also be supplied via env var without
        # ever persisting it to disk (plan §12.3)
        "api_key": os.environ.get("ATLAS_BEDROCK_API_KEY") or llm.get("api_key", ""),
    }


def set_llm_api_key(api_key: str) -> None:
    doc = load_config()
    llm = doc.setdefault("llm", tomlkit.table())
    llm["api_key"] = api_key
    save_config(doc)


def get_connection(name: str) -> dict | None:
    doc = load_config()
    connections = doc.get("connections", {})
    conn = connections.get(name)
    return dict(conn) if conn is not None else None


def list_connections() -> dict[str, dict]:
    doc = load_config()
    return {name: dict(conn) for name, conn in doc.get("connections", {}).items()}


def set_connection(name: str, *, aws_profile: str, region: str, assume_role_arn: str = "", mfa_serial: str = "") -> None:
    doc = load_config()
    connections = doc.setdefault("connections", tomlkit.table(is_super_table=True))
    table = tomlkit.table()
    table["aws_profile"] = aws_profile
    table["region"] = region
    table["assume_role_arn"] = assume_role_arn
    table["mfa_serial"] = mfa_serial
    connections[name] = table
    save_config(doc)


def remove_connection(name: str) -> bool:
    doc = load_config()
    connections = doc.get("connections", {})
    if name not in connections:
        return False
    del connections[name]
    if doc.get("default_connection") == name:
        doc["default_connection"] = ""
    save_config(doc)
    return True


def get_default_connection() -> str:
    doc = load_config()
    return doc.get("default_connection", "") or ""


def set_default_connection(name: str) -> None:
    doc = load_config()
    doc["default_connection"] = name
    save_config(doc)
