"""Document text extraction for PDF, DOCX, PPTX and XLSX.

Extraction is deliberately conservative: no OCR, no macros, no embedded
objects. Every format is cut into labeled sections so an agent can page
through a large document instead of loading it whole.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal, Protocol

from pypdf import PdfReader

EXTRACTOR_VERSION = 2
MAX_PAGES_PER_CALL = 200
MIN_TEXT_CHARS = 20
SCANNED_HEAD_PAGES = 3

MAX_EXTRACT_CHARS = 100_000
DOCX_BLOCKS_PER_SECTION = 40
XLSX_MAX_ROWS = 500
XLSX_MAX_COLS = 40

DocumentKind = Literal[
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

CACHED_KINDS = frozenset({"pdf", "docx", "pptx", "xlsx"})


class DocumentError(Exception):
    """A document cannot be read (corrupt, encrypted, unsupported)."""


@dataclass(frozen=True, slots=True)
class ExtractedSection:
    index: int
    label: str
    text: str
    name: str | None = None  # spreadsheet name, for XLSX


@dataclass(frozen=True, slots=True)
class ExtractedDocument:
    kind: DocumentKind
    sections: list[ExtractedSection]
    total_sections: int
    text_layer: bool = True
    note: str | None = None


class _Cache(Protocol):
    def get(self, path: Path, variant: str = "") -> ExtractedDocument | None: ...

    def put(self, path: Path, document: ExtractedDocument, variant: str = "") -> None: ...


# ---------------------------------------------------------------- PDF


def extract_pdf(path: Path) -> ExtractedDocument:
    try:
        reader = PdfReader(str(path))
    except Exception as exc:  # pypdf raises several unrelated types
        raise DocumentError(f"not a valid PDF: {exc}") from None

    if reader.is_encrypted:
        raise DocumentError("password-protected PDF; unlock it before reading")

    texts: list[str] = []
    for page in reader.pages:
        try:
            texts.append((page.extract_text() or "").strip())
        except Exception:
            texts.append("[page unreadable]")

    head = texts[:SCANNED_HEAD_PAGES]
    if sum(len(text) for text in head) < MIN_TEXT_CHARS:
        return ExtractedDocument(
            kind="pdf",
            sections=[],
            total_sections=len(texts),
            text_layer=False,
            note="no text layer detected (scanned PDF?); OCR is not supported",
        )

    sections = [
        ExtractedSection(index=number, label=f"S. {number}", text=text)
        for number, text in enumerate(texts, start=1)
    ]
    return ExtractedDocument(kind="pdf", sections=sections, total_sections=len(sections))


# ---------------------------------------------------------------- DOCX


def extract_docx(path: Path) -> ExtractedDocument:
    try:
        from docx import Document as DocxDocument
        from docx.oxml.table import CT_Tbl
        from docx.oxml.text.paragraph import CT_P
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        document = DocxDocument(str(path))
    except Exception as exc:
        raise DocumentError(f"not a valid DOCX file: {exc}") from None

    blocks: list[tuple[str, str | None]] = []
    heading: str | None = None

    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            paragraph = Paragraph(child, document)
            text = paragraph.text.strip()
            if not text:
                continue
            style = (paragraph.style.name or "").lower()
            if style.startswith("heading") or style == "title":
                heading = text
            blocks.append((text, heading))
        elif isinstance(child, CT_Tbl):
            table = Table(child, document)
            lines = []
            for row in table.rows:
                cells = [" ".join(cell.text.split()) for cell in row.cells]
                if any(cells):
                    lines.append("\t".join(cells))
            if lines:
                blocks.append(("\n".join(lines), heading))

    sections: list[ExtractedSection] = []
    used = 0
    truncated = False
    for offset in range(0, len(blocks), DOCX_BLOCKS_PER_SECTION):
        chunk = blocks[offset : offset + DOCX_BLOCKS_PER_SECTION]
        start, end = offset + 1, offset + len(chunk)
        label = f"Blocks {start}-{end}"
        section_heading = chunk[-1][1]
        if section_heading:
            label += f" - {section_heading}"
        text = "\n\n".join(item[0] for item in chunk)
        remaining = MAX_EXTRACT_CHARS - used
        if remaining <= 0:
            truncated = True
            break
        if len(text) > remaining:
            text = text[:remaining]
            truncated = True
        sections.append(ExtractedSection(index=len(sections) + 1, label=label, text=text))
        used += len(text)
        if truncated:
            break

    note = f"extraction truncated after {MAX_EXTRACT_CHARS} characters" if truncated else None
    return ExtractedDocument(
        kind="docx", sections=sections, total_sections=len(sections), note=note
    )


# ---------------------------------------------------------------- PPTX


def extract_pptx(path: Path, *, include_notes: bool = False) -> ExtractedDocument:
    try:
        from pptx import Presentation

        presentation = Presentation(str(path))
    except Exception as exc:
        raise DocumentError(f"not a valid PPTX file: {exc}") from None

    sections: list[ExtractedSection] = []
    used = 0
    truncated = False

    for number, slide in enumerate(presentation.slides, start=1):
        parts: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                text = shape.text_frame.text.strip()
                if text:
                    parts.append(text)
            if getattr(shape, "has_table", False):
                rows = []
                for row in shape.table.rows:
                    cells = [" ".join(cell.text.split()) for cell in row.cells]
                    if any(cells):
                        rows.append("\t".join(cells))
                if rows:
                    parts.append("\n".join(rows))

        if include_notes and slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                parts.append(f"[Notes]\n{notes}")

        text = "\n\n".join(parts).strip() or "[empty]"
        remaining = MAX_EXTRACT_CHARS - used
        if remaining <= 0:
            truncated = True
            break
        if len(text) > remaining:
            text = text[:remaining]
            truncated = True
        sections.append(ExtractedSection(index=number, label=f"Slide {number}", text=text))
        used += len(text)
        if truncated:
            break

    note = f"extraction truncated after {MAX_EXTRACT_CHARS} characters" if truncated else None
    return ExtractedDocument(
        kind="pptx", sections=sections, total_sections=len(sections), note=note
    )


# ---------------------------------------------------------------- XLSX


def _cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return " ".join(str(value).split())


def extract_xlsx(path: Path) -> ExtractedDocument:
    try:
        from openpyxl import load_workbook

        workbook = load_workbook(filename=str(path), read_only=True, data_only=True)
    except Exception as exc:
        raise DocumentError(f"not a valid XLSX file: {exc}") from None

    sections: list[ExtractedSection] = []
    used = 0
    truncated = False

    try:
        for number, sheet in enumerate(workbook.worksheets, start=1):
            rows: list[str] = []
            width = 0
            for row in sheet.iter_rows(
                min_row=1,
                max_row=XLSX_MAX_ROWS,
                max_col=XLSX_MAX_COLS,
                values_only=True,
            ):
                cells = [_cell_text(value) for value in row]
                width = max(width, len(cells))
                if any(cells):
                    rows.append("\t".join(cells).rstrip("\t"))

            available = sheet.max_row if isinstance(sheet.max_row, int) else len(rows)
            label = f"Sheet: {sheet.title}"
            if sheet.sheet_state != "visible":
                label += " (hidden)"
            label += f" - {available} rows x {sheet.max_column or width} cols"
            if available > len(rows):
                label += f" (showing first {XLSX_MAX_ROWS})"

            text = "\n".join(rows)
            remaining = MAX_EXTRACT_CHARS - used
            if remaining <= 0:
                truncated = True
                break
            if len(text) > remaining:
                text = text[:remaining]
                truncated = True
            sections.append(
                ExtractedSection(index=number, label=label, text=text, name=sheet.title)
            )
            used += len(text)
            if truncated:
                break
    finally:
        workbook.close()

    note = f"extraction truncated after {MAX_EXTRACT_CHARS} characters" if truncated else None
    return ExtractedDocument(
        kind="xlsx", sections=sections, total_sections=len(sections), note=note
    )


# ---------------------------------------------------------------- selection and cache


def extract_document(
    path: Path, kind: DocumentKind, *, include_notes: bool = False
) -> ExtractedDocument:
    if kind == "pdf":
        return extract_pdf(path)
    if kind == "docx":
        return extract_docx(path)
    if kind == "pptx":
        return extract_pptx(path, include_notes=include_notes)
    if kind == "xlsx":
        return extract_xlsx(path)
    raise DocumentError(f"unsupported document kind: {kind}")


def extraction_kind(kind: str) -> DocumentKind | None:
    """Map a sniffed kind to an extractor kind, or None when unsupported."""
    if kind == "pdf-locked":
        return "pdf"  # extraction raises the proper encrypted error
    if kind in (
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
    ):
        return kind  # type: ignore[return-value]
    return None


def extract_with_cache(
    path: Path,
    kind: DocumentKind,
    *,
    cache: _Cache | None = None,
    include_notes: bool = False,
) -> ExtractedDocument:
    variant = "notes" if kind == "pptx" and include_notes else ""
    if cache is not None:
        cached = cache.get(path, variant)
        if cached is not None:
            return cached
    document = extract_document(path, kind, include_notes=include_notes)
    if cache is not None:
        cache.put(path, document, variant)
    return document


_SECTION_RE = re.compile(r"^\s*(\d+)\s*$")


def parse_section_spec(
    spec: str,
    total: int,
    *,
    what: str = "sections",
    max_items: int = MAX_PAGES_PER_CALL,
) -> list[int]:
    """Parse "3", "2-5" or "5-" into 1-based indices.

    The number of requested items is capped, not the index, so a range deep
    inside a large document still works.
    """
    text = spec.strip()
    if "-" in text:
        left, _, right = text.partition("-")
        left, right = left.strip(), right.strip()
        if not left and not right:
            raise DocumentError(f"invalid {what} range {spec!r}; use '3', '2-5' or '5-'")
        try:
            start = int(left) if left else 1
            end = int(right) if right else total
        except ValueError:
            raise DocumentError(f"invalid {what} range {spec!r}; use '3', '2-5' or '5-'") from None
    else:
        if _SECTION_RE.match(text) is None:
            raise DocumentError(f"invalid {what} range {spec!r}; use '3', '2-5' or '5-'")
        start = end = int(text)

    if start < 1:
        raise DocumentError(f"{what} are 1-based")
    if end < start:
        raise DocumentError(f"invalid {what} range {spec!r}: end is before start")
    if start > total:
        single = what[:-1] if what.endswith("s") else what
        raise DocumentError(f"{single} {start} is beyond the document ({total} {what})")
    end = min(end, total)
    if end - start + 1 > max_items:
        raise DocumentError(f"requested {end - start + 1} {what}; at most {max_items} per call")
    return list(range(start, end + 1))


def default_sections(total: int) -> list[int]:
    return list(range(1, min(total, MAX_PAGES_PER_CALL) + 1))
