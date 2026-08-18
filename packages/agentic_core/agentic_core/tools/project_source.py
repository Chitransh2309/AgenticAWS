"""Pluggable project-file abstraction (plan §11.4) so fs_tools.py isn't
hardcoded to local disk -- both the CLI's LocalFileSource here and, in a
later web phase, an S3-backed source share the exact same path-scoping,
secret-denylist, and write-allowlist rules, defined once in this shared
layer rather than duplicated per concrete source.
"""
import fnmatch
import re
from pathlib import Path
from typing import Protocol

# Anything matching these must never be returned by list_files/read_file --
# either because it's a real secret (flows through the LLM API call and into
# audit logs otherwise) or because it's a huge dependency/build/cache
# directory that's never useful context and can blow the model's context
# window on its own (fs_glob("**/*") over a real Python/Node project's .venv
# or node_modules can easily be tens of thousands of files).
_SECRET_DENYLIST = [
    ".env",
    ".env.*",
    ".git/**",
    "node_modules/**",
    ".venv/**",
    "venv/**",
    "__pycache__/**",
    ".next/**",
    "dist/**",
    "build/**",
    ".tox/**",
    ".mypy_cache/**",
    ".pytest_cache/**",
    "**/*.pem",
    "**/*.key",
    "**/id_rsa",
    "**/id_rsa.*",
    "**/*.pfx",
    "**/*.p12",
    "**/credentials",
    "**/*credentials*.json",
]

# fs_write only ever accepts paths matching one of these -- hard-coded, not
# user-extensible (plan §11.4).
_WRITE_ALLOWLIST = [
    ".env",
    ".env.local",
    ".env.production",
    "config.json",
    "public/config.json",
]

_MAX_READ_BYTES = 200_000


def _path_suffixes(path: str) -> list[str]:
    """['a/b/c', 'b/c', 'c'] for 'a/b/c' -- lets a pattern match a file no
    matter how deeply nested it is (a bare fnmatch of the full path only
    ever matches a file sitting at the project root)."""
    parts = path.split("/")
    return ["/".join(parts[i:]) for i in range(len(parts))]


def _matches_any(path: str, patterns: list[str]) -> bool:
    normalized = path.replace("\\", "/").lstrip("/")
    suffixes = _path_suffixes(normalized)
    for pattern in patterns:
        # A leading "**/" is redundant once we already check every suffix --
        # strip it so e.g. "**/*.pem" and root-level "id.pem" still match
        # (fnmatch's "**" requires a literal "/" in the string to match at
        # all, which a root-level file never has).
        core = pattern[3:] if pattern.startswith("**/") else pattern
        if any(fnmatch.fnmatch(suffix, core) for suffix in suffixes):
            return True
    return False


def is_denied_for_read(path: str) -> bool:
    return _matches_any(path, _SECRET_DENYLIST)


def is_allowed_for_write(path: str) -> bool:
    return _matches_any(path, _WRITE_ALLOWLIST)


class FileSourceError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ProjectFileSource(Protocol):
    def list_files(self, pattern: str) -> list[str]: ...
    def read_file(self, path: str) -> str: ...
    def write_file(self, path: str, content: str) -> None: ...
    def grep(self, pattern: str, path_glob: str) -> list[dict]: ...


class LocalFileSource:
    """The CLI's implementation (plan §11.4): the REPL's CWD at startup (or
    an explicit --project-dir), reads/writes real local files directly.
    Always available in the CLI -- the working directory always exists."""

    def __init__(self, root: Path):
        self.root = root.resolve()

    def _resolve(self, path: str) -> Path:
        candidate = (self.root / path).resolve()
        if not (candidate == self.root or candidate.is_relative_to(self.root)):
            raise FileSourceError(f"Path escapes project root: {path}")
        return candidate

    def list_files(self, pattern: str) -> list[str]:
        matches = sorted(
            str(p.relative_to(self.root)).replace("\\", "/") for p in self.root.glob(pattern) if p.is_file()
        )
        return [m for m in matches if not is_denied_for_read(m)]

    def read_file(self, path: str) -> str:
        if is_denied_for_read(path):
            raise FileSourceError(f"Reading this path is not permitted: {path}")
        target = self._resolve(path)
        if not target.is_file():
            raise FileSourceError(f"No such file: {path}")
        data = target.read_bytes()
        if b"\x00" in data[:8192]:
            raise FileSourceError(f"Binary file, skipping: {path}")
        return data[:_MAX_READ_BYTES].decode("utf-8", errors="replace")

    def write_file(self, path: str, content: str) -> None:
        if not is_allowed_for_write(path):
            raise FileSourceError(f"Writing this path is not permitted: {path}")
        target = self._resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def grep(self, pattern: str, path_glob: str) -> list[dict]:
        regex = re.compile(pattern)
        results = []
        for rel_path in self.list_files(path_glob):
            try:
                text = self.read_file(rel_path)
            except FileSourceError:
                continue
            for line_no, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    results.append({"path": rel_path, "line": line_no, "text": line[:300]})
        return results
