"""prompt_toolkit REPL input (plan §16): history, auto-suggest, and a custom
keybinding so bare Enter submits while Alt+Enter inserts a literal newline
-- the inverse of prompt_toolkit's own multiline default, needed to match
Claude Code's input feel.
"""
from prompt_toolkit import PromptSession
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.keys import Keys

from atlas.config.settings import HISTORY_PATH, ensure_atlas_home


def _keybindings() -> KeyBindings:
    bindings = KeyBindings()

    @bindings.add(Keys.Enter)
    def _submit(event):
        event.current_buffer.validate_and_handle()

    @bindings.add(Keys.Escape, Keys.Enter)
    def _newline(event):
        event.current_buffer.insert_text("\n")

    return bindings


def build_session() -> PromptSession:
    ensure_atlas_home()
    return PromptSession(
        history=FileHistory(str(HISTORY_PATH)),
        auto_suggest=AutoSuggestFromHistory(),
        multiline=True,
        key_bindings=_keybindings(),
    )
