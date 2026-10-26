"""Cheap file type detection.

Only magic bytes and container structure; no format parsers here. The
document kinds are used to route files to the right extractor.
"""

from __future__ import annotations

import stat
import zipfile
from pathlib import Path
from typing import Literal

FileKind = Literal["file", "dir", "symlink", "other"]
ContentKind = Literal["text", "binary", "empty"]
DocumentKind = Literal["pdf", "pdf-locked", "docx", "pptx", "xlsx", "ole", "zip"]
SubKind = Literal[
    "code",
    "markdown",
    "json",
    "csv",
    "yaml",
    "toml",
    "xml",
    "html",
    "log",
    "text",
    "pdf",
    "pdf-locked",
    "docx",
    "pptx",
    "xlsx",
    "ole",
    "zip",
]

TEXT_SAMPLE_BYTES = 8192
PDF_ENCRYPT_MARKER = b"/Encrypt"
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

_CODE_EXTENSIONS = frozenset(
    {
        ".py",
        ".pyi",
        ".js",
        ".mjs",
        ".cjs",
        ".ts",
        ".tsx",
        ".jsx",
        ".go",
        ".rs",
        ".java",
        ".kt",
        ".kts",
        ".scala",
        ".c",
        ".h",
        ".cc",
        ".cpp",
        ".cxx",
        ".hpp",
        ".cs",
        ".rb",
        ".php",
        ".pl",
        ".lua",
        ".sh",
        ".bash",
        ".zsh",
        ".fish",
        ".ps1",
        ".swift",
        ".dart",
        ".ex",
        ".exs",
        ".erl",
        ".hs",
        ".clj",
        ".r",
        ".sql",
        ".css",
        ".scss",
        ".sass",
        ".less",
        ".vue",
        ".svelte",
        ".gradle",
        ".cmake",
    }
)

_CODE_NAMES = frozenset(
    {
        "makefile",
        "dockerfile",
        "containerfile",
        "justfile",
        "rakefile",
        "gemfile",
        "procfile",
    }
)

_SUBKIND_BY_EXTENSION: dict[str, SubKind] = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".rst": "markdown",
    ".adoc": "markdown",
    ".json": "json",
    ".jsonl": "json",
    ".jsonc": "json",
    ".ipynb": "json",
    ".csv": "csv",
    ".tsv": "csv",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".xml": "xml",
    ".xsd": "xml",
    ".xsl": "xml",
    ".svg": "xml",
    ".plist": "xml",
    ".html": "html",
    ".htm": "html",
    ".log": "log",
    ".pdf": "pdf",
    ".docx": "docx",
    ".pptx": "pptx",
    ".xlsx": "xlsx",
    ".xlsm": "xlsx",
    ".doc": "ole",
    ".xls": "ole",
    ".ppt": "ole",
    ".zip": "zip",
}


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


def subkind_for(path: Path) -> SubKind:
    """Extension-based hint, used when the file is not opened."""
    if path.name.lower() in _CODE_NAMES:
        return "code"
    suffix = path.suffix.lower()
    if suffix in _CODE_EXTENSIONS:
        return "code"
    return _SUBKIND_BY_EXTENSION.get(suffix, "text")


def document_kind(path: Path) -> DocumentKind | None:
    """Detect documents by magic bytes and OOXML container members."""
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            head = handle.read(TEXT_SAMPLE_BYTES)
            if not head:
                return None
            if head.startswith(b"%PDF-"):
                if PDF_ENCRYPT_MARKER in head:
                    return "pdf-locked"
                handle.seek(max(0, size - 4096))
                tail = handle.read(4096)
                return "pdf-locked" if PDF_ENCRYPT_MARKER in tail else "pdf"
            if head.startswith(OLE_MAGIC):
                return "ole"
            if not head.startswith(b"PK\x03\x04"):
                return None
    except OSError:
        return None

    return _ooxml_kind(path)


def _ooxml_kind(path: Path) -> DocumentKind:
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
    except (zipfile.BadZipFile, OSError):
        return "zip"
    if "word/document.xml" in names:
        return "docx"
    if "ppt/presentation.xml" in names:
        return "pptx"
    if "xl/workbook.xml" in names:
        return "xlsx"
    return "zip"
