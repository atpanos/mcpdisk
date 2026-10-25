"""Read a text file with optional line range.

Binary files are rejected with a pointer to read_document (added in a later
step). Symlinks are followed only after Roots.resolve() re-checks the target,
and only regular files are opened.
"""

from __future__ import annotations

import stat

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from ..roots import PathOutsideRoots, Roots
from ..sniff import TEXT_SAMPLE_BYTES
from ..util.text import decode_text, render_numbered

DEFAULT_MAX_BYTES = 2_000_000
HARD_MAX_BYTES = 50_000_000


class ReadResult(BaseModel):
    """Result of read_file."""

    path: str
    encoding: str
    start_line: int = Field(description="First line number included in text")
    end_line: int = Field(description="Last line number included; 0 when empty")
    total_lines: int | None = Field(
        description="Total line count, or null when the byte limit cut the file"
    )
    truncated: bool
    text: str = Field(description="Lines prefixed with their 1-based line number")
    note: str | None = None


def read_file(
    roots: Roots,
    *,
    path: str,
    start_line: int = 1,
    end_line: int | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> ReadResult:
    try:
        target = roots.resolve(path)
    except PathOutsideRoots as exc:
        raise ToolError(str(exc)) from None

    try:
        info = target.stat()
    except FileNotFoundError:
        raise ToolError(f"Path does not exist: {target}") from None
    except OSError as exc:
        raise ToolError(f"Cannot stat {target}: {exc.strerror or exc}") from None

    if stat.S_ISDIR(info.st_mode):
        raise ToolError(f"Not a file: {target}. Use list_directory for directories.")
    if not stat.S_ISREG(info.st_mode):
        raise ToolError(f"Not a regular file: {target}. Only regular files can be read.")

    start_line = max(1, start_line)
    if end_line is not None and end_line < start_line:
        end_line = start_line
    byte_limit = max(1024, min(max_bytes, HARD_MAX_BYTES))

    if info.st_size == 0:
        return ReadResult(
            path=str(target),
            encoding="utf-8",
            start_line=start_line,
            end_line=0,
            total_lines=0,
            truncated=False,
            text="",
            note="File is empty",
        )

    with target.open("rb") as handle:
        data = handle.read(byte_limit)

    if data.startswith(b"%PDF-"):
        raise ToolError(f"binary file (PDF): {target}. Use read_document to read it by page.")
    if b"\x00" in data[:TEXT_SAMPLE_BYTES]:
        raise ToolError(
            f"binary file: {target}. Use stat_path to inspect it; "
            "document readers arrive in later steps."
        )

    truncated = info.st_size > len(data)
    if truncated:
        # Keep only complete lines; a cut multi-byte character would otherwise
        # be misdetected as cp1252.
        cut = data.rfind(b"\n")
        if cut != -1:
            data = data[: cut + 1]

    text, encoding = decode_text(data)
    lines = text.splitlines()
    total_lines: int | None = None if truncated else len(lines)

    if start_line > len(lines):
        note = f"start_line {start_line} is beyond the read portion ({len(lines)} lines)"
        return ReadResult(
            path=str(target),
            encoding=encoding,
            start_line=start_line,
            end_line=0,
            total_lines=total_lines,
            truncated=truncated,
            text="",
            note=note,
        )

    stop = len(lines) if end_line is None else min(end_line, len(lines))
    selected = lines[start_line - 1 : stop]
    actual_end = start_line + len(selected) - 1 if selected else 0

    return ReadResult(
        path=str(target),
        encoding=encoding,
        start_line=start_line,
        end_line=actual_end,
        total_lines=total_lines,
        truncated=truncated,
        text=render_numbered(selected, first_line=start_line),
        note=None,
    )
