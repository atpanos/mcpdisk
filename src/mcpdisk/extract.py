"""PDF text extraction.

Only text-layer extraction; OCR is deliberately out of scope. A PDF whose
first pages contain almost no text is reported as ``scanned`` instead of
returning garbage.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

EXTRACTOR_VERSION = 1
MAX_PAGES_PER_CALL = 200
MIN_TEXT_CHARS = 20
SCANNED_HEAD_PAGES = 3


class DocumentError(Exception):
    """A document cannot be read (corrupt, encrypted, unsupported)."""


@dataclass(frozen=True, slots=True)
class ExtractedPage:
    number: int  # 1-based
    text: str


def extract_pdf(path: Path) -> list[ExtractedPage]:
    """Extract text for every page.

    Raises DocumentError for unreadable or encrypted files. Individual broken
    pages are marked instead of aborting the whole document.
    """
    try:
        reader = PdfReader(str(path))
    except Exception as exc:  # pypdf raises several unrelated types
        raise DocumentError(f"not a valid PDF: {exc}") from None

    if reader.is_encrypted:
        raise DocumentError("password-protected PDF; unlock it before reading")

    pages: list[ExtractedPage] = []
    for number, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = "[page unreadable]"
        pages.append(ExtractedPage(number=number, text=text.strip()))
    return pages


def has_text_layer(pages: list[ExtractedPage]) -> bool:
    """Cheap heuristic: a scanned PDF has almost no extractable text."""
    head = pages[:SCANNED_HEAD_PAGES]
    return sum(len(page.text) for page in head) >= MIN_TEXT_CHARS


_SECTION_RE = re.compile(r"^\s*(\d+)\s*$")


def parse_section_spec(spec: str, total: int) -> list[int]:
    """Parse "3", "2-5" or "5-" into 1-based page numbers.

    The number of requested pages is capped, not the page number, so a range
    deep inside a large document still works.
    """
    text = spec.strip()
    if "-" in text:
        left, _, right = text.partition("-")
        left, right = left.strip(), right.strip()
        if not left and not right:
            raise DocumentError(f"invalid section range {spec!r}; use '3', '2-5' or '5-'")
        try:
            start = int(left) if left else 1
            end = int(right) if right else total
        except ValueError:
            raise DocumentError(f"invalid section range {spec!r}; use '3', '2-5' or '5-'") from None
    else:
        if _SECTION_RE.match(text) is None:
            raise DocumentError(f"invalid section range {spec!r}; use '3', '2-5' or '5-'")
        start = end = int(text)

    if start < 1:
        raise DocumentError("sections are 1-based")
    if end < start:
        raise DocumentError(f"invalid section range {spec!r}: end is before start")
    if start > total:
        raise DocumentError(f"section {start} is beyond the document ({total} pages)")
    end = min(end, total)
    if end - start + 1 > MAX_PAGES_PER_CALL:
        raise DocumentError(
            f"requested {end - start + 1} pages; at most {MAX_PAGES_PER_CALL} per call"
        )
    return list(range(start, end + 1))


def default_sections(total: int) -> list[int]:
    return list(range(1, min(total, MAX_PAGES_PER_CALL) + 1))
