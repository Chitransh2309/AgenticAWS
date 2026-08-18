from pathlib import Path

from agentic_core.tools.base import ToolContext
from agentic_core.tools.fs_tools import (
    FsGlobInput,
    FsGrepInput,
    FsReadInput,
    FsWriteInput,
    fs_glob,
    fs_grep,
    fs_read,
    fs_write,
)
from agentic_core.tools.project_source import LocalFileSource


def _make_ctx(root: Path) -> ToolContext:
    return ToolContext(client=lambda s: None, account_id=None, region="us-east-1", project_source=LocalFileSource(root))


def test_fs_glob_excludes_secrets(tmp_path):
    (tmp_path / ".env").write_text("SECRET=1")
    (tmp_path / "app.py").write_text("print('hi')")
    ctx = _make_ctx(tmp_path)

    result = fs_glob(ctx, FsGlobInput(pattern="**/*"))
    assert result.success
    assert set(result.output["files"]) == {"app.py"}


def test_fs_read_refuses_secret_files(tmp_path):
    (tmp_path / ".env").write_text("SECRET=1")
    ctx = _make_ctx(tmp_path)

    result = fs_read(ctx, FsReadInput(path=".env"))
    assert not result.success
    assert "not permitted" in result.error


def test_fs_read_returns_file_content(tmp_path):
    (tmp_path / "app.py").write_text("print('hello')")
    ctx = _make_ctx(tmp_path)

    result = fs_read(ctx, FsReadInput(path="app.py"))
    assert result.success
    assert result.output["content"] == "print('hello')"


def test_fs_grep_finds_matches(tmp_path):
    (tmp_path / "app.py").write_text("def hello():\n    pass\n")
    ctx = _make_ctx(tmp_path)

    result = fs_grep(ctx, FsGrepInput(pattern="hello", path_glob="**/*.py"))
    assert result.success
    assert result.output["matches"][0]["line"] == 1


def test_fs_write_only_allows_config_files(tmp_path):
    ctx = _make_ctx(tmp_path)

    denied = fs_write(ctx, FsWriteInput(path="app.py", content="pwned"))
    assert not denied.success

    allowed = fs_write(ctx, FsWriteInput(path="config.json", content='{"a": 1}'))
    assert allowed.success
    assert (tmp_path / "config.json").read_text() == '{"a": 1}'


def test_fs_denylist_and_allowlist_apply_to_nested_paths(tmp_path):
    # A bare fnmatch of the full path only ever matches a file sitting at the
    # project root -- backend/.env, backend/node_modules/**, and
    # frontend/config.json (all realistic in a real frontend+backend repo
    # layout) must be covered too, not just top-level .env/config.json.
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / ".env").write_text("SECRET=1")
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "app.py").write_text("print('hi')")
    ctx = _make_ctx(tmp_path)

    globbed = fs_glob(ctx, FsGlobInput(pattern="**/*"))
    assert "backend/.env" not in globbed.output["files"]

    read = fs_read(ctx, FsReadInput(path="backend/.env"))
    assert not read.success
    assert "not permitted" in read.error

    denied_write = fs_write(ctx, FsWriteInput(path="frontend/app.py", content="pwned"))
    assert not denied_write.success

    allowed_write = fs_write(ctx, FsWriteInput(path="frontend/config.json", content='{"apiUrl": "http://x"}'))
    assert allowed_write.success
    assert (tmp_path / "frontend" / "config.json").read_text() == '{"apiUrl": "http://x"}'


def test_fs_glob_excludes_bulk_dependency_dirs(tmp_path):
    # .venv isn't a secret, but sweeping a real Python project's venv into a
    # single fs_glob("**/*") call can be tens of thousands of files -- easily
    # enough to blow the model's context window on its own. Same reasoning
    # already applied to node_modules; this covers the other common ones.
    for bulky in ("node_modules", ".venv", "venv", "__pycache__", ".next", "dist", "build"):
        d = tmp_path / bulky
        d.mkdir()
        (d / "somefile.txt").write_text("noise")
    (tmp_path / "app.py").write_text("print('hi')")
    ctx = _make_ctx(tmp_path)

    result = fs_glob(ctx, FsGlobInput(pattern="**/*"))
    assert result.success
    assert result.output["files"] == ["app.py"]


def test_fs_glob_paginates_large_result_sets(tmp_path):
    for i in range(1200):
        (tmp_path / f"file_{i:04d}.txt").write_text("x")
    ctx = _make_ctx(tmp_path)

    first_page = fs_glob(ctx, FsGlobInput(pattern="**/*"))
    assert first_page.success
    assert len(first_page.output["files"]) == 500
    assert first_page.output["total_matches"] == 1200
    assert "offset=500" in first_page.output["note"]

    second_page = fs_glob(ctx, FsGlobInput(pattern="**/*", offset=500))
    assert len(second_page.output["files"]) == 500
    assert second_page.output["files"][0] != first_page.output["files"][0]

    last_page = fs_glob(ctx, FsGlobInput(pattern="**/*", offset=1000))
    assert len(last_page.output["files"]) == 200
    assert "note" not in last_page.output


def test_fs_read_blocks_path_escape(tmp_path):
    ctx = _make_ctx(tmp_path)
    result = fs_read(ctx, FsReadInput(path="../../etc/passwd"))
    assert not result.success
    assert "escapes project root" in result.error


def test_fs_tools_without_project_source():
    ctx = ToolContext(client=lambda s: None, account_id=None, region="us-east-1", project_source=None)
    result = fs_glob(ctx, FsGlobInput())
    assert not result.success
    assert "No project attached" in result.error
