"""Text decoding and rendering helpers for file reads."""

from __future__ import annotations

import codecs

MAX_LINE_CHARS = 2000


def decode_text(data: bytes) -> tuple[str, str]:
    """Decode bytes, tolerating non-UTF-8 files.

    Returns ``(text, encoding)``. UTF-8 with BOM is reported as
    ``utf-8-sig``; anything else falls back to cp1252 so an agent still gets
    content instead of an error.
    """
    if data.startswith(codecs.BOM_UTF8):
        return data.decode("utf-8-sig", errors="replace"), "utf-8-sig"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace"), "cp1252"


def cap_line(line: str, limit: int = MAX_LINE_CHARS) -> str:
    """Shorten very long lines so one minified file cannot flood the context."""
    if len(line) <= limit:
        return line
    return line[:limit] + "…"


def render_numbered(lines: list[str], *, first_line: int) -> str:
    """Render lines with 1-based line numbers and a tab separator."""
    return "\n".join(
        f"{number:6d}\t{cap_line(line)}" for number, line in enumerate(lines, start=first_line)
    )
