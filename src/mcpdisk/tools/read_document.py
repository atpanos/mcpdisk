"""Read documents (PDF, Office, notebooks, mail, HTML, SQLite, archives)."""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from ..cache import ExtractionCache
from ..extract import (
    CACHED_KINDS,
    XLSX_MAX_ROWS,
    DocumentError,
    ExtractedDocument,
    default_sections,
    extract_with_cache,
    extraction_kind,
    parse_section_spec,
)
from ..extract_special import extract_special_document
from ..roots import PathOutsideRoots, Roots
from ..sniff import document_kind

DEFAULT_MAX_CHARS = 20_000
HARD_MAX_CHARS = 100_000
MIN_MAX_CHARS = 50

DEFAULT_XLSX_ROWS = 100


class DocumentSection(BaseModel):
    index: int = Field(description="1-based page, slide, block or sheet index")
    label: str = Field(description="Human-readable label, e.g. 'S. 12' or 'Slide 4'")
    text: str


class Document(BaseModel):
    """Result of read_document."""

    path: str
    kind: Literal[
        "pdf",
        "docx",
        "pptx",
        "xlsx",
        "ipynb",
        "eml",
        "srt",
        "vtt",
        "html",
        "sqlite",
        "zip",
        "tar",
    ]
    sections: list[DocumentSection]
    total_sections: int
    truncated: bool
    note: str | None = None


def read_document(
    roots: Roots,
    *,
    path: str,
    sections: str | None = None,
    sheet: str | None = None,
    rows: str | None = None,
    include_notes: bool = False,
    include_outputs: bool = False,
    entry: str | None = None,
    table: str | None = None,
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

    sniffed = document_kind(target)
    if sniffed == "ole":
        raise ToolError(
            f"legacy or encrypted Office file: {target}. "
            "Only OOXML (docx, pptx, xlsx) is supported."
        )
    if sniffed == "gzip":
        raise ToolError(f"gzip file: {target}. Only tar archives (including .tgz) are supported.")
    kind = extraction_kind(sniffed) if sniffed is not None else None
    if kind is None:
        raise ToolError(
            f"Unsupported document type: {target}. Supported: PDF, DOCX, PPTX, "
            "XLSX, IPYNB, EML, SRT, VTT, HTML, SQLite, ZIP, TAR."
        )

    try:
        if kind in CACHED_KINDS:
            extracted = extract_with_cache(target, kind, cache=cache, include_notes=include_notes)
        else:
            extracted = extract_special_document(
                target,
                kind,
                include_outputs=include_outputs,
                entry=entry,
                table=table,
            )
    except DocumentError as exc:
        raise ToolError(str(exc)) from None

    if not extracted.text_layer:
        return Document(
            path=str(target),
            kind=extracted.kind,
            sections=[],
            total_sections=extracted.total_sections,
            truncated=False,
            note=extracted.note,
        )

    budget = max(MIN_MAX_CHARS, min(max_chars, HARD_MAX_CHARS))

    if extracted.kind == "xlsx":
        return _read_xlsx(target, extracted, sheet=sheet, rows=rows, budget=budget)

    if extracted.kind in ("sqlite", "zip", "tar"):
        return _read_single(target, extracted, budget=budget)

    return _read_sections(target, extracted, sections=sections, budget=budget)


def _read_single(
    target: Path,
    extracted: ExtractedDocument,
    *,
    budget: int,
) -> Document:
    section = extracted.sections[0] if extracted.sections else None
    if section is None:
        return Document(
            path=str(target),
            kind=extracted.kind,
            sections=[],
            total_sections=extracted.total_sections,
            truncated=extracted.note is not None,
            note=extracted.note or "no content",
        )

    text = section.text
    truncated = len(text) > budget
    if truncated:
        text = text[:budget]

    note = extracted.note
    if truncated and note is None:
        note = f"truncated to {budget} characters"

    return Document(
        path=str(target),
        kind=extracted.kind,
        sections=[DocumentSection(index=section.index, label=section.label, text=text)],
        total_sections=extracted.total_sections,
        truncated=truncated or extracted.note is not None,
        note=note,
    )


def _read_single(
    target: Path,
    extracted: ExtractedDocument,
    *,
    budget: int,
) -> Document:
    section = extracted.sections[0] if extracted.sections else None
    if section is None:
        return Document(
            path=str(target),
            kind=extracted.kind,
            sections=[],
            total_sections=extracted.total_sections,
            truncated=extracted.note is not None,
            note=extracted.note or "no content",
        )

    text = section.text
    truncated = len(text) > budget
    if truncated:
        text = text[:budget]

    note = extracted.note
    if truncated and note is None:
        note = f"truncated to {budget} characters"

    return Document(
        path=str(target),
        kind=extracted.kind,
        sections=[DocumentSection(index=section.index, label=section.label, text=text)],
        total_sections=extracted.total_sections,
        truncated=truncated or extracted.note is not None,
        note=note,
    )


def _read_sections(
    target: Path,
    extracted: ExtractedDocument,
    *,
    sections: str | None,
    budget: int,
) -> Document:
    try:
        wanted = (
            parse_section_spec(sections, len(extracted.sections))
            if sections
            else default_sections(len(extracted.sections))
        )
    except DocumentError as exc:
        raise ToolError(str(exc)) from None

    by_index = {section.index: section for section in extracted.sections}
    selected: list[DocumentSection] = []
    used = 0
    truncated = False

    for number in wanted:
        section = by_index.get(number)
        if section is None:
            continue
        remaining = budget - used
        if remaining <= 0:
            truncated = True
            break
        text = section.text
        if len(text) > remaining:
            text = text[:remaining]
            truncated = True
        if text:
            selected.append(DocumentSection(index=number, label=section.label, text=text))
        used += len(text)
        if truncated:
            break

    note = extracted.note
    if truncated and note is None:
        note = f"truncated to {budget} characters"

    return Document(
        path=str(target),
        kind=extracted.kind,
        sections=selected,
        total_sections=extracted.total_sections,
        truncated=truncated or extracted.note is not None,
        note=note,
    )


def _read_xlsx(
    target: Path,
    extracted: ExtractedDocument,
    *,
    sheet: str | None,
    rows: str | None,
    budget: int,
) -> Document:
    if sheet is None:
        listing = [
            DocumentSection(index=section.index, label=section.label, text="")
            for section in extracted.sections
        ]
        return Document(
            path=str(target),
            kind="xlsx",
            sections=listing,
            total_sections=len(listing),
            truncated=extracted.note is not None,
            note=extracted.note,
        )

    match = next((section for section in extracted.sections if section.name == sheet), None)
    if match is None:
        available = ", ".join(section.name or section.label for section in extracted.sections)
        raise ToolError(f"Sheet not found: {sheet!r}. Available sheets: {available}")

    lines = match.text.splitlines()
    if not lines:
        return Document(
            path=str(target),
            kind="xlsx",
            sections=[DocumentSection(index=match.index, label=match.label, text="")],
            total_sections=len(extracted.sections),
            truncated=extracted.note is not None,
            note=extracted.note or "sheet is empty",
        )

    spec = rows or f"1-{min(DEFAULT_XLSX_ROWS, len(lines))}"
    try:
        wanted = parse_section_spec(spec, len(lines), what="rows", max_items=XLSX_MAX_ROWS)
    except DocumentError as exc:
        raise ToolError(str(exc)) from None

    text = "\n".join(lines[number - 1] for number in wanted)
    truncated = len(text) > budget
    if truncated:
        text = text[:budget]
    label = f"{match.label}, rows {wanted[0]}-{wanted[-1]}"

    note = extracted.note
    if truncated and note is None:
        note = f"truncated to {budget} characters"

    return Document(
        path=str(target),
        kind="xlsx",
        sections=[DocumentSection(index=match.index, label=label, text=text)],
        total_sections=len(extracted.sections),
        truncated=truncated or extracted.note is not None,
        note=note,
    )
