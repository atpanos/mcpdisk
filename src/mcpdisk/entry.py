"""Shared entry model used by listings and metadata."""

from __future__ import annotations

import os
import stat
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

from .sniff import ContentKind, FileKind, content_kind, kind_from_mode


class Entry(BaseModel):
    """One filesystem entry."""

    path: str = Field(description="Absolute path")
    name: str
    kind: FileKind
    size: int = Field(description="Size in bytes (0 for directories)")
    mtime: str = Field(description="Modification time, ISO 8601 UTC")
    mode: str = Field(description="Permission string, e.g. -rw-r--r--")
    symlink_target: str | None = None
    content: ContentKind | None = Field(
        default=None,
        description="Text/binary classification; only filled by stat_path",
    )


def describe(path: Path, *, with_content: bool = False) -> Entry:
    """Build an Entry from lstat(); symlinks are never followed."""
    st = path.lstat()
    kind = kind_from_mode(st.st_mode)
    target = os.readlink(path) if kind == "symlink" else None

    content: ContentKind | None = None
    if with_content and kind == "file":
        try:
            content = content_kind(path)
        except OSError:
            content = None

    return Entry(
        path=str(path),
        name=path.name,
        kind=kind,
        size=st.st_size if kind != "dir" else 0,
        mtime=_iso_utc(st.st_mtime),
        mode=stat.filemode(st.st_mode),
        symlink_target=target,
        content=content,
    )


def _iso_utc(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=UTC).isoformat(timespec="seconds")
