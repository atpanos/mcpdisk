"""Read a PDF page by page."""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from ..cache import ExtractionCache
from ..extract import (
    DocumentError,
    ExtractedPage,
    default_sections,
    extract_pdf,
    has_text_layer,
    parse_section_spec,
)
from ..roots import PathOutsideRoots, Roots

DEFAULT_MAX_CHARS = 20_000
HARD_MAX_CHARS = 100_000
MIN_MAX_CHARS = 50


class DocumentSection(BaseModel):
    index: int = Field(description="1-based page number")
    label: str = Field(description="Human-readable label, e.g. 'S. 12'")
    text: str


class Document(BaseModel):
    """Result of read_document."""

    path: str
    kind: Literal["pdf"]
    sections: list[DocumentSection]
    total_sections: int
    truncated: bool
    note: str | None = None


def read_document(
    roots: Roots,
    *,
    path: str,
    sections: str | None = None,
    max_chars: int = DEFAULT_MAX_CHARS,
    cache: ExtractionCache | None = None,
) -> Document:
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
        raise ToolError(f"Not a regular file: {target}")

    if not _is_pdf(target):
        raise ToolError(f"Unsupported document type: {target}. Only PDF is supported in this step.")

    pages = _pages(target, cache)

    if not has_text_layer(pages):
        return Document(
            path=str(target),
            kind="pdf",
            sections=[],
            total_sections=len(pages),
            truncated=False,
            note="no text layer detected (scanned PDF?); OCR is not supported",
        )

    try:
        wanted = (
            parse_section_spec(sections, len(pages)) if sections else default_sections(len(pages))
        )
    except DocumentError as exc:
        raise ToolError(str(exc)) from None

    budget = max(MIN_MAX_CHARS, min(max_chars, HARD_MAX_CHARS))
    by_number = {page.number: page for page in pages}

    selected: list[DocumentSection] = []
    used = 0
    truncated = False
    for number in wanted:
        page = by_number.get(number)
        if page is None:
            continue
        remaining = budget - used
        if remaining <= 0:
            truncated = True
            break
        text = page.text
        if len(text) > remaining:
            text = text[:remaining]
            truncated = True
        if text:
            selected.append(DocumentSection(index=number, label=f"S. {number}", text=text))
        used += len(text)
        if truncated:
            break

    return Document(
        path=str(target),
        kind="pdf",
        sections=selected,
        total_sections=len(pages),
        truncated=truncated,
        note=f"truncated to {budget} characters" if truncated else None,
    )


def _is_pdf(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(5) == b"%PDF-"
    except OSError:
        return False


def _pages(path: Path, cache: ExtractionCache | None) -> list[ExtractedPage]:
    if cache is not None:
        cached = cache.get(path)
        if cached is not None:
            return cached
    try:
        pages = extract_pdf(path)
    except DocumentError as exc:
        raise ToolError(str(exc)) from None
    if cache is not None:
        cache.put(path, pages)
    return pages
