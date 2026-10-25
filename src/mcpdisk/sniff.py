"""Cheap file type detection.

Only extension- and byte-based hints; no format parsers here. Document
formats (PDF, OOXML, ...) are added in later steps.
"""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Literal

FileKind = Literal["file", "dir", "symlink", "other"]
ContentKind = Literal["text", "binary", "empty"]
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
]

TEXT_SAMPLE_BYTES = 8192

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
    """Extension-based hint for text files."""
    if path.name.lower() in _CODE_NAMES:
        return "code"
    suffix = path.suffix.lower()
    if suffix in _CODE_EXTENSIONS:
        return "code"
    return _SUBKIND_BY_EXTENSION.get(suffix, "text")


_PDF_ENCRYPT_MARKER = b"/Encrypt"


def pdf_kind(path: Path) -> Literal["pdf", "pdf-locked"] | None:
    """Cheap magic check: is this a PDF, and does it look encrypted?

    The encryption dictionary usually sits in the trailer, so both the head
    and the tail are inspected. Extraction still verifies encryption properly.
    """
    try:
        stat_result = path.stat()
        with path.open("rb") as handle:
            head = handle.read(TEXT_SAMPLE_BYTES)
            if not head.startswith(b"%PDF-"):
                return None
            if _PDF_ENCRYPT_MARKER in head:
                return "pdf-locked"
            handle.seek(max(0, stat_result.st_size - 4096))
            tail = handle.read(4096)
    except OSError:
        return None
    return "pdf-locked" if _PDF_ENCRYPT_MARKER in tail else "pdf"
