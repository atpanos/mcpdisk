"""Extractors for notebooks, mail, subtitles, HTML, SQLite and archives."""

from __future__ import annotations

import email
import json
import re
import sqlite3
from email import policy
from pathlib import Path
from urllib.parse import quote

from .extract import (
    MAX_EXTRACT_CHARS,
    DocumentError,
    DocumentKind,
    ExtractedDocument,
    ExtractedSection,
)
from .util.container import (
    MAX_ENTRY_BYTES,
    ArchiveError,
    is_safe_name,
    list_tar,
    list_zip,
    read_tar_entry,
    read_zip_entry,
)

NOTEBOOK_MAX_OUTPUT_CHARS = 2000
SUBTITLE_BLOCKS_PER_SECTION = 100
HTML_LINES_PER_SECTION = 200
MAX_MAIL_PARTS = 50


def _cap(text: str, limit: int = MAX_EXTRACT_CHARS) -> str:
    return text if len(text) <= limit else text[:limit] + "\n[... truncated]"


# ---------------------------------------------------------------- notebook


def _join_source(value: object) -> str:
    if isinstance(value, list):
        return "".join(str(item) for item in value)
    return str(value or "")


def _outputs_text(outputs: object) -> str:
    parts: list[str] = []
    for output in outputs or []:
        if not isinstance(output, dict):
            continue
        kind = output.get("output_type")
        if kind == "stream":
            parts.append(_join_source(output.get("text")))
        elif kind in ("execute_result", "display_data"):
            data = output.get("data") or {}
            if isinstance(data, dict) and data.get("text/plain"):
                parts.append(_join_source(data["text/plain"]))
        elif kind == "error":
            parts.append(f"{output.get('ename', 'Error')}: {output.get('evalue', '')}")
    text = "\n".join(part for part in parts if part.strip())
    return text[:NOTEBOOK_MAX_OUTPUT_CHARS]


def extract_ipynb(path: Path, *, include_outputs: bool = False) -> ExtractedDocument:
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError) as exc:
        raise DocumentError(f"not a valid notebook: {exc}") from None

    cells = payload.get("cells") if isinstance(payload, dict) else None
    if not isinstance(cells, list):
        raise DocumentError("not a valid notebook: no cells array")

    sections: list[ExtractedSection] = []
    used = 0
    for number, cell in enumerate(cells, start=1):
        cell_type = str(cell.get("cell_type", "unknown")) if isinstance(cell, dict) else "unknown"
        source = _join_source(cell.get("source")) if isinstance(cell, dict) else ""
        parts = [source]
        if include_outputs and isinstance(cell, dict):
            outputs = _outputs_text(cell.get("outputs"))
            if outputs:
                parts.append(f"[Output]\n{outputs}")
        text = "\n".join(part for part in parts if part).strip() or "[empty]"
        if used + len(text) > MAX_EXTRACT_CHARS:
            text = text[: MAX_EXTRACT_CHARS - used]
        sections.append(
            ExtractedSection(index=number, label=f"Cell {number} ({cell_type})", text=text)
        )
        used += len(text)
        if used >= MAX_EXTRACT_CHARS:
            break

    note = "extraction truncated" if len(sections) < len(cells) else None
    return ExtractedDocument(kind="ipynb", sections=sections, total_sections=len(cells), note=note)


# ---------------------------------------------------------------- mail and HTML


_HTML_BLOCK_TAGS = (
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "li",
    "blockquote",
    "pre",
    "td",
    "th",
    "dt",
    "dd",
    "figcaption",
    "caption",
)


def html_to_text(markup: str) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(markup, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()

    lines: list[str] = []
    for block in soup.find_all(_HTML_BLOCK_TAGS):
        if block.find_parent(_HTML_BLOCK_TAGS):
            continue
        text = block.get_text(" ", strip=True)
        if text:
            lines.append(text)

    if not lines:
        text = soup.get_text(" ", strip=True)
        if text:
            lines.append(text)

    return "\n".join(lines).strip()


def extract_html(path: Path) -> ExtractedDocument:
    try:
        markup = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise DocumentError(f"cannot read HTML: {exc}") from None

    text = html_to_text(markup)
    if not text:
        return ExtractedDocument(
            kind="html",
            sections=[ExtractedSection(index=1, label="Text", text="[empty]")],
            total_sections=1,
        )

    lines = text.splitlines()
    sections: list[ExtractedSection] = []
    used = 0
    for offset in range(0, len(lines), HTML_LINES_PER_SECTION):
        chunk = lines[offset : offset + HTML_LINES_PER_SECTION]
        section_text = "\n".join(chunk)
        if used + len(section_text) > MAX_EXTRACT_CHARS:
            section_text = section_text[: MAX_EXTRACT_CHARS - used]
        sections.append(
            ExtractedSection(
                index=len(sections) + 1,
                label=f"Lines {offset + 1}-{offset + len(chunk)}",
                text=section_text,
            )
        )
        used += len(section_text)
        if used >= MAX_EXTRACT_CHARS:
            break

    return ExtractedDocument(kind="html", sections=sections, total_sections=len(sections))


def extract_eml(path: Path) -> ExtractedDocument:
    try:
        message = email.message_from_bytes(path.read_bytes(), policy=policy.default)
    except (OSError, ValueError) as exc:
        raise DocumentError(f"not a valid EML file: {exc}") from None

    headers = [
        f"From: {message.get('From', '')}",
        f"To: {message.get('To', '')}",
        f"Date: {message.get('Date', '')}",
        f"Subject: {message.get('Subject', '')}",
    ]
    sections: list[ExtractedSection] = [
        ExtractedSection(index=1, label="Headers", text="\n".join(headers))
    ]
    attachments: list[str] = []
    body_parts = 0

    for part in message.walk():
        if part.is_multipart():
            continue
        content_type = part.get_content_type()
        if content_type in ("text/plain", "text/html") and body_parts < MAX_MAIL_PARTS:
            try:
                payload = part.get_content()
            except Exception:
                payload = ""
            text = payload if isinstance(payload, str) else str(payload)
            if content_type == "text/html":
                text = html_to_text(text)
            if text.strip():
                body_parts += 1
                sections.append(
                    ExtractedSection(
                        index=len(sections) + 1,
                        label=f"Body ({content_type})",
                        text=_cap(text.strip()),
                    )
                )
        else:
            filename = part.get_filename() or f"part-{len(attachments) + 1}"
            raw = part.get_payload(decode=True) or b""
            attachments.append(f"{filename}\t{content_type}\t{len(raw)} bytes")

    if attachments:
        sections.append(
            ExtractedSection(
                index=len(sections) + 1,
                label="Attachments",
                text="\n".join(attachments),
            )
        )

    return ExtractedDocument(kind="eml", sections=sections, total_sections=len(sections))


# ---------------------------------------------------------------- subtitles


_TIMESTAMP = re.compile(r"\d{1,2}:\d{2}:\d{2}[,.]\d{3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[,.]\d{3}")


def _parse_cues(text: str, *, vtt: bool) -> list[tuple[str, str]]:
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n"))
    cues: list[tuple[str, str]] = []
    for block in blocks:
        lines = [line for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        if vtt and lines[0].strip().upper().startswith("WEBVTT"):
            lines = lines[1:]
            if not lines:
                continue
        timestamp_index = next((index for index, line in enumerate(lines) if "-->" in line), None)
        if timestamp_index is None:
            continue
        stamp = lines[timestamp_index].split("-->")[0].strip()
        content = "\n".join(lines[timestamp_index + 1 :]).strip()
        if content:
            cues.append((stamp, content))
    return cues


def extract_subtitles(path: Path, *, kind: str) -> ExtractedDocument:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise DocumentError(f"cannot read subtitles: {exc}") from None

    cues = _parse_cues(text, vtt=kind == "vtt")
    if not cues:
        fallback = text.strip() or "[empty]"
        return ExtractedDocument(
            kind=kind,  # type: ignore[arg-type]
            sections=[ExtractedSection(index=1, label="Text", text=_cap(fallback))],
            total_sections=1,
        )

    sections: list[ExtractedSection] = []
    used = 0
    for offset in range(0, len(cues), SUBTITLE_BLOCKS_PER_SECTION):
        chunk = cues[offset : offset + SUBTITLE_BLOCKS_PER_SECTION]
        body = "\n\n".join(f"[{stamp}] {content}" for stamp, content in chunk)
        sections.append(ExtractedSection(index=len(sections) + 1, label=chunk[0][0], text=body))
        used += len(body)
        if used >= MAX_EXTRACT_CHARS:
            break

    return ExtractedDocument(
        kind=kind,  # type: ignore[arg-type]
        sections=sections,
        total_sections=len(sections),
        note="extraction truncated"
        if len(sections) * SUBTITLE_BLOCKS_PER_SECTION < len(cues)
        else None,
    )


# ---------------------------------------------------------------- SQLite


def _sql_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    return " ".join(str(value).split())


def extract_sqlite(path: Path, *, table: str | None = None) -> ExtractedDocument:
    uri = f"file:{quote(str(path))}?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise DocumentError(f"not a valid SQLite database: {exc}") from None

    try:
        connection.execute("PRAGMA query_only = ON")
        names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
                "ORDER BY name"
            )
        ]

        if table is None:
            lines: list[str] = []
            for name in names:
                quoted = name.replace('"', '""')
                columns = connection.execute(f'PRAGMA table_info("{quoted}")').fetchall()
                count = connection.execute(f'SELECT COUNT(*) FROM "{quoted}"').fetchone()[0]
                column_names = ", ".join(str(column[1]) for column in columns)
                lines.append(f"{name} ({count} rows): {column_names}")
            text = "\n".join(lines) or "[no tables]"
            return ExtractedDocument(
                kind="sqlite",
                sections=[ExtractedSection(index=1, label="Schema", text=text)],
                total_sections=1,
            )

        if table not in names:
            available = ", ".join(names) or "none"
            raise DocumentError(f"table not found: {table}. Available: {available}")

        quoted = table.replace('"', '""')
        cursor = connection.execute(f'SELECT * FROM "{quoted}" LIMIT 100')
        header = [description[0] for description in cursor.description or []]
        rows = cursor.fetchall()
        lines = ["\t".join(header)]
        lines.extend("\t".join(_sql_value(value) for value in row) for row in rows)
        return ExtractedDocument(
            kind="sqlite",
            sections=[
                ExtractedSection(
                    index=1,
                    label=f"Table: {table} - {len(rows)} rows",
                    text=_cap("\n".join(lines)),
                )
            ],
            total_sections=1,
        )
    except sqlite3.DatabaseError as exc:
        raise DocumentError(f"not a valid SQLite database: {exc}") from None
    finally:
        connection.close()


# ---------------------------------------------------------------- archives


def _entry_document(kind: DocumentKind, name: str, data: bytes) -> ExtractedDocument:
    if b"\x00" not in data[:8192] and not data.startswith(b"%PDF-"):
        text = data.decode("utf-8", errors="replace")
        section = ExtractedSection(index=1, label=f"Entry: {name}", text=_cap(text))
    else:
        section = ExtractedSection(
            index=1,
            label=f"Entry: {name} (binary)",
            text=f"{len(data)} bytes; binary content is not decoded",
        )
    return ExtractedDocument(kind=kind, sections=[section], total_sections=1)


def _listing_document(kind: DocumentKind, listing) -> ExtractedDocument:
    lines = []
    for entry in listing.entries:
        suffix = f"  [{entry.note}]" if entry.note else ""
        lines.append(f"{entry.kind}\t{entry.size}\t{entry.name}{suffix}")
    text = "\n".join(lines) or "[empty archive]"
    if listing.truncated:
        text += f"\n... {listing.total - len(listing.entries)} more entries"
    return ExtractedDocument(
        kind=kind,
        sections=[ExtractedSection(index=1, label=f"Archive ({listing.total} entries)", text=text)],
        total_sections=1,
        note="listing truncated" if listing.truncated else None,
    )


def extract_zip(path: Path, *, entry: str | None = None) -> ExtractedDocument:
    try:
        if entry is None:
            return _listing_document("zip", list_zip(path))
        if not is_safe_name(entry):
            raise ArchiveError(f"refusing unsafe entry name: {entry}")
        return _entry_document("zip", entry, read_zip_entry(path, entry, max_bytes=MAX_ENTRY_BYTES))
    except ArchiveError as exc:
        raise DocumentError(str(exc)) from None


def extract_tar(path: Path, *, entry: str | None = None) -> ExtractedDocument:
    try:
        if entry is None:
            return _listing_document("tar", list_tar(path))
        if not is_safe_name(entry):
            raise ArchiveError(f"refusing unsafe entry name: {entry}")
        return _entry_document("tar", entry, read_tar_entry(path, entry, max_bytes=MAX_ENTRY_BYTES))
    except ArchiveError as exc:
        raise DocumentError(str(exc)) from None


# ---------------------------------------------------------------- dispatch


def extract_special_document(
    path: Path,
    kind: DocumentKind,
    *,
    include_outputs: bool = False,
    entry: str | None = None,
    table: str | None = None,
) -> ExtractedDocument:
    if kind == "ipynb":
        return extract_ipynb(path, include_outputs=include_outputs)
    if kind == "eml":
        return extract_eml(path)
    if kind in ("srt", "vtt"):
        return extract_subtitles(path, kind=kind)
    if kind == "html":
        return extract_html(path)
    if kind == "sqlite":
        return extract_sqlite(path, table=table)
    if kind == "zip":
        return extract_zip(path, entry=entry)
    if kind == "tar":
        return extract_tar(path, entry=entry)
    raise DocumentError(f"unsupported special document kind: {kind}")
