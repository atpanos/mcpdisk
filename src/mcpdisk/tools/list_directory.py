"""List a directory tree, bounded by depth and result count."""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from ..entry import Entry, describe
from ..roots import PathOutsideRoots, Roots

MAX_DEPTH = 3
MAX_LIMIT = 2000


class DirectoryListing(BaseModel):
    """Result of list_directory."""

    path: str = Field(description="Absolute path that was listed")
    entries: list[Entry]
    returned: int = Field(description="Number of entries in this response")
    truncated: bool = Field(description="True when the limit stopped the listing")
    limit: int


def list_directory(
    roots: Roots,
    *,
    path: str = ".",
    depth: int = 1,
    include_hidden: bool = False,
    limit: int = 500,
) -> DirectoryListing:
    try:
        # Follow the final symlink and re-check: listing must never leave the roots.
        base = roots.resolve(path)
    except PathOutsideRoots as exc:
        raise ToolError(str(exc)) from None

    if not base.exists():
        raise ToolError(f"Path does not exist: {base}")
    if not base.is_dir():
        raise ToolError(f"Not a directory: {base}. Use stat_path for metadata.")

    depth = max(1, min(depth, MAX_DEPTH))
    limit = max(1, min(limit, MAX_LIMIT))

    entries: list[Entry] = []
    truncated = False
    # Depth-first with an explicit stack: no recursion limit, stable order.
    stack: list[tuple[Path, int]] = [(base, 1)]

    while stack:
        current, level = stack.pop()
        try:
            with os.scandir(current) as iterator:
                items = list(iterator)
        except PermissionError:
            continue

        items.sort(key=lambda item: (not item.is_dir(follow_symlinks=False), item.name.lower()))

        subdirs: list[tuple[Path, int]] = []
        for item in items:
            if not include_hidden and item.name.startswith("."):
                continue
            if len(entries) >= limit:
                truncated = True
                break

            child = Path(item.path)
            try:
                entries.append(describe(child))
            except OSError:
                # Entry vanished or is unreadable between scandir and lstat.
                continue

            if level < depth and item.is_dir(follow_symlinks=False):
                subdirs.append((child, level + 1))

        if truncated:
            break
        # Reversed so the first subdirectory is walked next.
        stack.extend(reversed(subdirs))

    return DirectoryListing(
        path=str(base),
        entries=entries,
        returned=len(entries),
        truncated=truncated,
        limit=limit,
    )
