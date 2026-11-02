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
DocumentKind = Literal[
    "pdf",
    "pdf-locked",
    "docx",
    "pptx",
    "xlsx",
    "ole",
    "zip",
    "tar",
    "gzip",
    "sqlite",
    "ipynb",
    "eml",
    "srt",
    "vtt",
    "html",
]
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
    "tar",
    "gzip",
    "sqlite",
    "ipynb",
    "eml",
    "srt",
    "vtt",
]

TEXT_DOCUMENT_KINDS = frozenset({"ipynb", "eml", "srt", "vtt", "html"})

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
    ".ipynb": "ipynb",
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
    ".tar": "tar",
    ".tgz": "tar",
    ".gz": "gzip",
    ".sqlite": "sqlite",
    ".sqlite3": "sqlite",
    ".db": "sqlite",
    ".eml": "eml",
    ".srt": "srt",
    ".vtt": "vtt",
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
    """Detect documents by magic bytes, container structure or extension."""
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
            if head.startswith(b"SQLite format 3\x00"):
                return "sqlite"
            if head.startswith(b"PK\x03\x04"):
                return _ooxml_kind(path)
            if head.startswith(b"\x1f\x8b"):
                return "tar" if _is_tar(path) else "gzip"
            if len(head) > 262 and head[257:262] == b"ustar":
                return "tar"
    except OSError:
        return None

    if b"\x00" in head:
        return None

    suffix = path.suffix.lower()
    if suffix == ".ipynb":
        return "ipynb"
    if suffix == ".eml":
        return "eml"
    if suffix == ".srt":
        return "srt"
    if suffix == ".vtt":
        return "vtt"
    if suffix in (".html", ".htm"):
        return "html"
    if suffix in (".sqlite", ".sqlite3", ".db"):
        # No magic: routing to SQLite produces a clear "not a database" error.
        return "sqlite"
    return None


def _is_tar(path: Path) -> bool:
    import tarfile

    try:
        with tarfile.open(path, "r:*") as archive:
            archive.next()
        return True
    except (tarfile.TarError, OSError):
        return False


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
