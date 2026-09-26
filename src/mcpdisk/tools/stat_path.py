"""Metadata for a single path, with a text/binary hint."""

from __future__ import annotations

from mcp.server.mcpserver.exceptions import ToolError

from ..entry import Entry, describe
from ..roots import PathOutsideRoots, Roots


def stat_path(roots: Roots, *, path: str) -> Entry:
    try:
        target = roots.resolve_entry(path)
    except PathOutsideRoots as exc:
        raise ToolError(str(exc)) from None

    try:
        return describe(target, with_content=True)
    except FileNotFoundError:
        raise ToolError(f"Path does not exist: {target}") from None
    except OSError as exc:
        raise ToolError(f"Cannot stat {target}: {exc.strerror or exc}") from None
