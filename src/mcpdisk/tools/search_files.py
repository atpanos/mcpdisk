"""Find files and directories by glob pattern."""

from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver.exceptions import ToolError
from pathspec import GitIgnoreSpec
from pathspec.patterns.gitignore.base import GitIgnorePatternError
from pydantic import BaseModel, Field

from ..entry import Entry, describe
from ..ignore import IgnoreRules, InvalidPattern
from ..roots import PathOutsideRoots, Roots
from ..walk import DEFAULT_MAX_ENTRIES, WalkOptions, WalkState, walk

SortOrder = Literal["name", "mtime_desc", "size_desc"]
StopReason = Literal["limit", "max_entries", "timeout"]

MAX_LIMIT = 2000


class SearchResult(BaseModel):
    """Result of search_files."""

    pattern: str
    root: str = Field(description="Absolute directory the search started in")
    matches: list[Entry]
    returned: int
    scanned: int = Field(description="Entries visited during the walk")
    skipped: int = Field(description="Directories that could not be read")
    truncated: bool
    stop_reason: StopReason | None = None


def search_files(
    roots: Roots,
    *,
    pattern: str,
    path: str = ".",
    max_depth: int = 8,
    include_hidden: bool = False,
    ignore: list[str] | None = None,
    limit: int = 200,
    sort: SortOrder = "name",
    max_entries: int = DEFAULT_MAX_ENTRIES,
    timeout_s: float = 15.0,
) -> SearchResult:
    pattern = pattern.strip()
    if not pattern:
        raise ToolError(
            "pattern must not be empty (examples: '*.py', 'src/**/*.toml', '/README.md')"
        )
    try:
        matcher = GitIgnoreSpec.from_lines([pattern])
    except GitIgnorePatternError as exc:
        raise ToolError(f"Invalid glob pattern {pattern!r}: {exc}") from None

    try:
        rules = IgnoreRules(ignore)
    except InvalidPattern as exc:
        raise ToolError(str(exc)) from None

    try:
        # Follow the final symlink and re-check: walking must never leave the roots.
        root = roots.resolve(path)
    except PathOutsideRoots as exc:
        raise ToolError(str(exc)) from None

    if not root.exists():
        raise ToolError(f"Path does not exist: {root}")
    if not root.is_dir():
        raise ToolError(f"Not a directory: {root}. Use stat_path for metadata.")

    limit = max(1, min(limit, MAX_LIMIT))
    options = WalkOptions(
        max_depth=max_depth,
        include_hidden=include_hidden,
        max_entries=max_entries,
        timeout_s=timeout_s,
    )
    state = WalkState()

    matches: list[Entry] = []
    stop_reason: StopReason | None = None

    for candidate in walk(root, rules, options, state):
        rel = candidate.relative_to(root).as_posix()
        if not matcher.match_file(rel):
            continue
        try:
            matches.append(describe(candidate))
        except OSError:
            state.skipped += 1
            continue
        if len(matches) >= limit:
            stop_reason = "limit"
            break

    if stop_reason is None:
        stop_reason = state.stop_reason

    _sort(matches, sort)

    return SearchResult(
        pattern=pattern,
        root=str(root),
        matches=matches,
        returned=len(matches),
        scanned=state.scanned,
        skipped=state.skipped,
        truncated=stop_reason is not None,
        stop_reason=stop_reason,
    )


def _sort(matches: list[Entry], order: SortOrder) -> None:
    if order == "mtime_desc":
        # ISO 8601 UTC strings sort chronologically.
        matches.sort(key=lambda entry: entry.mtime, reverse=True)
    elif order == "size_desc":
        matches.sort(key=lambda entry: entry.size, reverse=True)
    else:
        matches.sort(key=lambda entry: (entry.name.lower(), entry.path))
