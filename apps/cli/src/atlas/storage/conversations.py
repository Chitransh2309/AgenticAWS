import json
import uuid
from datetime import datetime, timezone

from atlas.storage.db import connect


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_conversation(*, connection_name: str | None, title: str | None = None) -> str:
    conv_id = str(uuid.uuid4())
    now = _now()
    with connect() as conn:
        conn.execute(
            "INSERT INTO conversations (id, title, connection_name, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (conv_id, title, connection_name, now, now),
        )
    return conv_id


def list_conversations(limit: int = 20) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, title, connection_name, created_at, updated_at FROM conversations "
            "ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_conversation(conversation_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT id, title, connection_name, created_at, updated_at FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
    return dict(row) if row else None


def touch_conversation(conversation_id: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (_now(), conversation_id))


def set_title_if_unset(conversation_id: str, title: str) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE conversations SET title = ? WHERE id = ? AND (title IS NULL OR title = '')",
            (title[:80], conversation_id),
        )


def append_message(conversation_id: str, role: str, content: dict) -> str:
    message_id = str(uuid.uuid4())
    with connect() as conn:
        conn.execute(
            "INSERT INTO messages (id, conversation_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (message_id, conversation_id, role, json.dumps(content), _now()),
        )
    touch_conversation(conversation_id)
    return message_id


def list_messages(conversation_id: str) -> list[dict]:
    """Full OpenAI-shape message history for feeding back into run_agent_turn."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY created_at",
            (conversation_id,),
        ).fetchall()
    return [{"role": row["role"], **json.loads(row["content"])} for row in rows]


def list_display_messages(conversation_id: str) -> list[dict]:
    """User-visible subset: plain user/assistant text, matching what the live
    REPL already renders as chat lines -- not the intermediate `tool` role
    rows or assistant rows that only proposed a tool call (content: None),
    which only appear as tool-call cards during a live turn."""
    messages = list_messages(conversation_id)
    return [
        {"role": m["role"], "content": m.get("content")}
        for m in messages
        if m["role"] in ("user", "assistant") and isinstance(m.get("content"), str)
    ]


def delete_conversation(conversation_id: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))


def record_audit(
    *,
    conversation_id: str,
    tool_name: str,
    tool_input: dict,
    status: str,
    result: dict | None = None,
    error: str | None = None,
) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log (id, conversation_id, tool_name, tool_input, status, result, error, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                conversation_id,
                tool_name,
                json.dumps(tool_input),
                status,
                json.dumps(result) if result is not None else None,
                error,
                _now(),
            ),
        )


def list_audit(limit: int = 50) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_log ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in rows]
