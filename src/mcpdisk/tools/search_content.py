"""Search file contents by literal or regular expression.

Text files are scanned in a bounded thread pool. Each file is read at most
``max_file_bytes``; binary files and oversized files are skipped and counted.
Regular expressions use the ``regex`` module so a catastrophic pattern can time
out per line instead of hanging the server.

With ``include_documents=True`` PDFs are collected separately, extracted once
through the shared cache, and searched page by page.
"""

from __future__ import annotations

import asyncio
import stat
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

import regex
from mcp.server.mcpserver.exceptions import ToolError
from pathspec import GitIgnoreSpec
from pathspec.patterns.gitignore.base import GitIgnorePatternError
from pydantic import BaseModel, Field

from ..cache import ExtractionCache
from ..extract import (
    DocumentError,
    ExtractedDocument,
    extract_with_cache,
    extraction_kind,
)
from ..ignore import IgnoreRules, InvalidPattern
from ..roots import PathOutsideRoots, Roots
from ..sniff import TEXT_SAMPLE_BYTES, document_kind
from ..util.text import cap_line
from ..walk import DEFAULT_MAX_ENTRIES, WalkOptions, WalkState, walk

CONCURRENCY = 8
BATCH_SIZE = CONCURRENCY * 4
MAX_PATTERN_CHARS = 500
MAX_CONTEXT_LINES = 5
MAX_RESULTS_CAP = 10_000  # keep in sync with the MCP_MAX_RESULTS upper bound in config
MAX_HITS_PER_FILE = 20
MAX_FILES = 20_000
DEFAULT_MAX_FILE_BYTES = 10 * 1024 * 1024
HARD_MAX_FILE_BYTES = 50 * 1024 * 1024
DEFAULT_MAX_DOCUMENTS = 50
DEFAULT_MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
DOCUMENT_SUFFIXES = frozenset({".pdf", ".docx", ".pptx", ".xlsx", ".xlsm"})
REGEX_TIMEOUT_S = 0.05

StopReason = Literal["max_results", "max_files", "max_documents", "timeout"]


class ContentMatch(BaseModel):
    """One matching line, in a text file or a PDF page."""

    path: str = Field(description="Absolute path")
    line: int = Field(description="1-based line number (within the page for documents)")
    column: int = Field(description="1-based column of the first match")
    page: int | None = Field(
        default=None, description="1-based page, slide or block number for documents"
    )
    label: str | None = Field(
        default=None, description="Document section label, e.g. 'S. 3' or 'Slide 2'"
    )
    text: str = Field(description="Matching line, capped at 500 characters")
    before: list[str] = Field(description="Context lines before the match")
    after: list[str] = Field(description="Context lines after the match")


class ContentResult(BaseModel):
    """Result of search_content."""

    pattern: str
    root: str
    matches: list[ContentMatch]
    files_scanned: int
    files_skipped_binary: int
    files_skipped_large: int
    files_skipped_error: int
    regex_timeouts: int
    documents_scanned: int = 0
    documents_skipped: int = 0
    truncated: bool
    stop_reason: StopReason | None = None


class _Matcher(Protocol):
    def find(self, line: str) -> int | None: ...


class _LiteralMatcher:
    __slots__ = ("_needle", "_case_sensitive")

    def __init__(self, pattern: str, case_sensitive: bool) -> None:
        self._needle = pattern if case_sensitive else pattern.lower()
        self._case_sensitive = case_sensitive

    def find(self, line: str) -> int | None:
        haystack = line if self._case_sensitive else line.lower()
        index = haystack.find(self._needle)
        return index if index >= 0 else None


class _RegexMatcher:
    __slots__ = ("_compiled",)

    def __init__(self, pattern: str, case_sensitive: bool) -> None:
        flags = 0 if case_sensitive else regex.IGNORECASE
        try:
            self._compiled = regex.compile(pattern, flags)
        except regex.error as exc:
            raise ToolError(f"Invalid regular expression {pattern!r}: {exc}") from None

    def find(self, line: str) -> int | None:
        match = self._compiled.search(line, timeout=REGEX_TIMEOUT_S)
        return match.start() if match is not None else None


@dataclass(slots=True)
class _FileScan:
    matches: list[ContentMatch] = field(default_factory=list)
    skipped_binary: bool = False
    skipped_large: bool = False
    skipped_error: bool = False
    regex_timeout: bool = False


def _scan_file(
    path: Path,
    matcher: _Matcher,
    *,
    context_lines: int,
    max_file_bytes: int,
) -> _FileScan:
    try:
        with path.open("rb") as handle:
            data = handle.read(max_file_bytes + 1)
    except OSError:
        return _FileScan(skipped_error=True)

    if len(data) > max_file_bytes:
        return _FileScan(skipped_large=True)
    if data.startswith(b"%PDF-"):
        # A PDF is a document, not a text file; use include_documents.
        return _FileScan(skipped_binary=True)
    if b"\x00" in data[:TEXT_SAMPLE_BYTES]:
        return _FileScan(skipped_binary=True)

    lines = data.decode("utf-8", errors="replace").splitlines()
    hits: list[ContentMatch] = []

    try:
        for index, line in enumerate(lines):
            column = matcher.find(line)
            if column is None:
                continue
            start = max(0, index - context_lines)
            hits.append(
                ContentMatch(
                    path=str(path),
                    line=index + 1,
                    column=column + 1,
                    text=cap_line(line),
                    before=[cap_line(item) for item in lines[start:index]],
                    after=[cap_line(item) for item in lines[index + 1 : index + 1 + context_lines]],
                )
            )
            if len(hits) >= MAX_HITS_PER_FILE:
                break
    except TimeoutError:
        return _FileScan(regex_timeout=True)

    return _FileScan(matches=hits)


def _scan_document(
    path: Path,
    document: ExtractedDocument,
    matcher: _Matcher,
) -> list[ContentMatch]:
    hits: list[ContentMatch] = []
    try:
        for section in document.sections:
            for index, line in enumerate(section.text.splitlines(), start=1):
                column = matcher.find(line)
                if column is None:
                    continue
                hits.append(
                    ContentMatch(
                        path=str(path),
                        page=section.index,
                        label=section.label,
                        line=index,
                        column=column + 1,
                        text=cap_line(line),
                        before=[],
                        after=[],
                    )
                )
                if len(hits) >= MAX_HITS_PER_FILE:
                    return hits
    except TimeoutError:
        return []
    return hits


async def _scan_async(
    path: Path,
    matcher: _Matcher,
    semaphore: asyncio.Semaphore,
    *,
    context_lines: int,
    max_file_bytes: int,
) -> _FileScan:
    async with semaphore:
        return await asyncio.to_thread(
            _scan_file,
            path,
            matcher,
            context_lines=context_lines,
            max_file_bytes=max_file_bytes,
        )


def _load_document(path: Path, cache: ExtractionCache | None) -> ExtractedDocument:
    kind = extraction_kind(document_kind(path) or "")
    if kind is None:
        raise DocumentError(f"unsupported document: {path}")
    return extract_with_cache(path, kind, cache=cache)


async def _load_document_async(
    path: Path,
    cache: ExtractionCache | None,
    semaphore: asyncio.Semaphore,
) -> ExtractedDocument:
    async with semaphore:
        return await asyncio.to_thread(_load_document, path, cache)


def _build_file_matcher(file_glob: str | None) -> GitIgnoreSpec | None:
    if not file_glob or not file_glob.strip():
        return None
    try:
        return GitIgnoreSpec.from_lines([file_glob.strip()])
    except GitIgnorePatternError as exc:
        raise ToolError(f"Invalid file_glob {file_glob!r}: {exc}") from None


async def search_content(
    roots: Roots,
    *,
    pattern: str,
    path: str = ".",
    is_regex: bool = False,
    case_sensitive: bool = False,
    file_glob: str | None = None,
    context_lines: int = 0,
    max_results: int = 100,
    max_depth: int = 16,
    include_hidden: bool = False,
    ignore: Sequence[str] | None = None,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_files: int = MAX_FILES,
    include_documents: bool = False,
    max_documents: int = DEFAULT_MAX_DOCUMENTS,
    max_document_bytes: int = DEFAULT_MAX_DOCUMENT_BYTES,
    cache: ExtractionCache | None = None,
    timeout_s: float = 15.0,
) -> ContentResult:
    pattern = pattern.strip()
    if not pattern:
        raise ToolError("pattern must not be empty")
    if len(pattern) > MAX_PATTERN_CHARS:
        raise ToolError(f"pattern is too long (max {MAX_PATTERN_CHARS} characters)")
    if "\n" in pattern or "\r" in pattern:
        raise ToolError("pattern must not contain line breaks; the search is line-based")

    matcher: _Matcher
    if is_regex:
        matcher = _RegexMatcher(pattern, case_sensitive)
    else:
        matcher = _LiteralMatcher(pattern, case_sensitive)

    try:
        rules = IgnoreRules(ignore)
    except InvalidPattern as exc:
        raise ToolError(str(exc)) from None

    file_matcher = _build_file_matcher(file_glob)

    try:
        root = roots.resolve(path)
    except PathOutsideRoots as exc:
        raise ToolError(str(exc)) from None

    if not root.exists():
        raise ToolError(f"Path does not exist: {root}")
    if not root.is_dir():
        raise ToolError(f"Not a directory: {root}. Use read_file for single files.")

    context_lines = max(0, min(context_lines, MAX_CONTEXT_LINES))
    max_results = max(1, min(max_results, MAX_RESULTS_CAP))
    max_depth = max(0, min(max_depth, 32))
    max_file_bytes = max(1024, min(max_file_bytes, HARD_MAX_FILE_BYTES))
    max_documents = max(0, min(max_documents, DEFAULT_MAX_DOCUMENTS))
    max_document_bytes = max(1024, min(max_document_bytes, HARD_MAX_FILE_BYTES))

    deadline = time.monotonic() + max(timeout_s, 0.0)

    state = WalkState()
    options = WalkOptions(
        max_depth=max_depth,
        include_hidden=include_hidden,
        max_entries=DEFAULT_MAX_ENTRIES,
        timeout_s=max(deadline - time.monotonic(), 0.0),
    )

    candidates: list[Path] = []
    document_candidates: list[Path] = []
    documents_skipped = 0
    document_cap_hit = False
    collection_reason: StopReason | None = None

    for candidate in walk(root, rules, options, state):
        try:
            info = candidate.lstat()
        except OSError:
            continue
        # Regular files only: excludes directories and symlinks.
        if not stat.S_ISREG(info.st_mode):
            continue
        if file_matcher is not None:
            rel = candidate.relative_to(root).as_posix()
            if not file_matcher.match_file(rel):
                continue

        if include_documents and candidate.suffix.lower() in DOCUMENT_SUFFIXES:
            if info.st_size > max_document_bytes:
                documents_skipped += 1
            elif len(document_candidates) < max_documents:
                document_candidates.append(candidate)
            else:
                document_cap_hit = True
            continue

        candidates.append(candidate)
        if len(candidates) >= max_files:
            collection_reason = "max_files"
            break

    if collection_reason is None and state.stop_reason is not None:
        # Leaving the walk early means not every file was considered.
        collection_reason = "timeout" if state.stop_reason == "timeout" else "max_files"
    if collection_reason is None and document_cap_hit:
        collection_reason = "max_documents"

    matches: list[ContentMatch] = []
    files_scanned = 0
    skipped_binary = 0
    skipped_large = 0
    skipped_error = 0
    regex_timeouts = 0
    documents_scanned = 0
    stop_reason: StopReason | None = collection_reason

    if (candidates or document_candidates) and stop_reason != "timeout":
        semaphore = asyncio.Semaphore(CONCURRENCY)
        remaining = max(deadline - time.monotonic(), 0.001)
        try:
            async with asyncio.timeout(remaining):
                for offset in range(0, len(candidates), BATCH_SIZE):
                    batch = candidates[offset : offset + BATCH_SIZE]
                    scans = await asyncio.gather(
                        *(
                            _scan_async(
                                item,
                                matcher,
                                semaphore,
                                context_lines=context_lines,
                                max_file_bytes=max_file_bytes,
                            )
                            for item in batch
                        )
                    )
                    for scan in scans:
                        files_scanned += 1
                        skipped_binary += int(scan.skipped_binary)
                        skipped_large += int(scan.skipped_large)
                        skipped_error += int(scan.skipped_error)
                        regex_timeouts += int(scan.regex_timeout)
                        if scan.regex_timeout or scan.skipped_large:
                            continue
                        matches.extend(scan.matches)
                        if len(matches) >= max_results:
                            matches = matches[:max_results]
                            stop_reason = "max_results"
                            break
                    if stop_reason == "max_results":
                        break
                    if time.monotonic() >= deadline:
                        stop_reason = "timeout"
                        break

                if include_documents and stop_reason != "max_results":
                    for document_path in document_candidates:
                        if time.monotonic() >= deadline:
                            stop_reason = "timeout"
                            break
                        try:
                            extracted = await _load_document_async(document_path, cache, semaphore)
                        except (DocumentError, OSError):
                            documents_skipped += 1
                            continue
                        if not extracted.text_layer or not extracted.sections:
                            documents_skipped += 1
                            continue
                        documents_scanned += 1
                        matches.extend(_scan_document(document_path, extracted, matcher))
                        if len(matches) >= max_results:
                            matches = matches[:max_results]
                            stop_reason = "max_results"
                            break
        except TimeoutError:
            stop_reason = "timeout"

    return ContentResult(
        pattern=pattern,
        root=str(root),
        matches=matches,
        files_scanned=files_scanned,
        files_skipped_binary=skipped_binary,
        files_skipped_large=skipped_large,
        files_skipped_error=skipped_error,
        regex_timeouts=regex_timeouts,
        documents_scanned=documents_scanned,
        documents_skipped=documents_skipped,
        truncated=stop_reason is not None,
        stop_reason=stop_reason,
    )
