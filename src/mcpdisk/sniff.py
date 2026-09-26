"""Cheap file type detection.

Step 01 only distinguishes the coarse kinds and text vs. binary. Document
formats (PDF, OOXML, ...) are added in later steps.
"""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Literal

FileKind = Literal["file", "dir", "symlink", "other"]
ContentKind = Literal["text", "binary", "empty"]

TEXT_SAMPLE_BYTES = 8192


def kind_from_mode(mode: int) -> FileKind:
    if stat.S_ISLNK(mode):
        return "symlink"
    if stat.S_ISDIR(mode):
        return "dir"
    if stat.S_ISREG(mode):
        return "file"
    return "other"


def content_kind(path: Path) -> ContentKind:
    """Classify regular file contents by looking for NUL bytes.

    Only called for regular files; callers must never pass FIFOs or devices.
    """
    with path.open("rb") as handle:
        head = handle.read(TEXT_SAMPLE_BYTES)
    if not head:
        return "empty"
    return "binary" if b"\x00" in head else "text"
