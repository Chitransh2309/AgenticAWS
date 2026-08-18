"""The model's window into the user's project (plan §11.4), modeled on how
Claude Code itself reads a codebase but read/write-scoped for safety. Backed
by whatever ProjectFileSource is attached to ctx.project_source -- these
functions never touch pathlib/open() directly themselves.
"""
from pydantic import BaseModel

from agentic_core.tools.base import ToolContext, ToolResult, ToolSpec
from agentic_core.tools.project_source import FileSourceError

# No fixed denylist can anticipate every huge directory a real project might
# contain -- this is the general safety net, so an unexpectedly large/messy
# project can't blow the model's context window on a single fs_glob call.
# offset lets the model page through if it genuinely needs to see more,
# rather than a hard cutoff with no way to see the rest.
_GLOB_PAGE_SIZE = 500


class FsGlobInput(BaseModel):
    pattern: str = "**/*"
    offset: int = 0


class FsReadInput(BaseModel):
    path: str


class FsGrepInput(BaseModel):
    pattern: str
    path_glob: str = "**/*"


class FsWriteInput(BaseModel):
    path: str
    content: str


def _no_source_result() -> ToolResult:
    return ToolResult(success=False, error="No project attached to this session.")


def fs_glob(ctx: ToolContext, params: FsGlobInput) -> ToolResult:
    if ctx.project_source is None:
        return _no_source_result()
    try:
        all_files = ctx.project_source.list_files(params.pattern)
    except FileSourceError as exc:
        return ToolResult(success=False, error=exc.message)

    page = all_files[params.offset : params.offset + _GLOB_PAGE_SIZE]
    total = len(all_files)
    output = {"files": page, "total_matches": total, "offset": params.offset}
    if params.offset + len(page) < total:
        output["note"] = (
            f"Showing matches {params.offset + 1}-{params.offset + len(page)} of {total}. Prefer narrowing "
            "the pattern (e.g. a specific subdirectory or file extension) over paging through all of them -- "
            f"but if you genuinely need more, call again with offset={params.offset + _GLOB_PAGE_SIZE}."
        )
    return ToolResult(success=True, output=output)


def fs_read(ctx: ToolContext, params: FsReadInput) -> ToolResult:
    if ctx.project_source is None:
        return _no_source_result()
    try:
        content = ctx.project_source.read_file(params.path)
    except FileSourceError as exc:
        return ToolResult(success=False, error=exc.message)
    return ToolResult(success=True, output={"path": params.path, "content": content})


def fs_grep(ctx: ToolContext, params: FsGrepInput) -> ToolResult:
    if ctx.project_source is None:
        return _no_source_result()
    try:
        matches = ctx.project_source.grep(params.pattern, params.path_glob)
    except FileSourceError as exc:
        return ToolResult(success=False, error=exc.message)
    return ToolResult(success=True, output={"matches": matches})


def fs_write(ctx: ToolContext, params: FsWriteInput) -> ToolResult:
    if ctx.project_source is None:
        return _no_source_result()
    try:
        ctx.project_source.write_file(params.path, params.content)
    except FileSourceError as exc:
        return ToolResult(success=False, error=exc.message)
    return ToolResult(
        success=True, output={"path": params.path, "bytes_written": len(params.content.encode("utf-8"))}
    )


def register_fs_tools(registry) -> None:
    registry.register(
        ToolSpec(
            name="fs_glob",
            description="List files in the attached project matching a glob pattern (e.g. '**/*.py'). Read-only. "
            "Capped at 500 results per call -- if the result says there are more, prefer narrowing the pattern "
            "(a subdirectory or extension) over paging with offset.",
            input_model=FsGlobInput,
            handler=fs_glob,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="fs_read",
            description="Read a file's contents from the attached project. Read-only, size-capped, "
            "binary and secret-looking files (.env, .git/**, *.pem, *.key, etc.) refused.",
            input_model=FsReadInput,
            handler=fs_read,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="fs_grep",
            description="Regex-search across the attached project's files matching a glob, "
            "returning matching lines with line numbers. Read-only.",
            input_model=FsGrepInput,
            handler=fs_grep,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="fs_write",
            description="Write to a config-shaped file in the attached project -- only "
            ".env, .env.local, .env.production, config.json, or public/config.json. "
            "Cannot write any other path, including source files.",
            input_model=FsWriteInput,
            handler=fs_write,
            requires_approval=True,
        )
    )
