"""Claude-Code-like token rendering (plan §16): tokens accumulate into a
buffer shown as lightly-styled plain text in a transient Live region so full
Markdown re-parsing isn't done per token; once the turn/tool-pause
completes, the buffer is re-rendered once in place as fully-parsed
rich.markdown.Markdown, which is what actually lands in scrollback.
"""
from rich.live import Live
from rich.markdown import Markdown
from rich.text import Text

from atlas.rendering.console import console


class StreamingRenderer:
    def __init__(self) -> None:
        self._buffer = ""
        self._live: Live | None = None

    def start(self) -> None:
        self._buffer = ""
        self._live = Live(Text(""), console=console, refresh_per_second=12, transient=True)
        self._live.start()

    def feed(self, delta: str) -> None:
        if self._live is None:
            self.start()
        self._buffer += delta
        self._live.update(Text(self._buffer))

    def finish(self) -> str:
        if self._live is not None:
            self._live.stop()
            self._live = None
        final = self._buffer
        self._buffer = ""
        if final:
            console.print(Markdown(final))
        return final

    def abort(self) -> None:
        if self._live is not None:
            self._live.stop()
            self._live = None
        self._buffer = ""
