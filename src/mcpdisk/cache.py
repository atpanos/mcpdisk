"""In-memory LRU cache for document extraction.

Extraction is the expensive part of reading a PDF; the key includes mtime and
size so a modified file is re-parsed automatically. The cache is per process.
"""

from __future__ import annotations

import os
from collections import OrderedDict
from pathlib import Path

from .extract import EXTRACTOR_VERSION, ExtractedPage

CacheKey = tuple[str, int, int, int]


class ExtractionCache:
    """Small LRU cache keyed by realpath, mtime, size and extractor version."""

    __slots__ = ("_entries", "_max_entries")

    def __init__(self, max_entries: int = 32) -> None:
        self._max_entries = max(1, max_entries)
        self._entries: OrderedDict[CacheKey, list[ExtractedPage]] = OrderedDict()

    def _key(self, path: Path) -> CacheKey:
        info = os.stat(path)
        return (str(path), info.st_mtime_ns, info.st_size, EXTRACTOR_VERSION)

    def get(self, path: Path) -> list[ExtractedPage] | None:
        key = self._key(path)
        pages = self._entries.get(key)
        if pages is None:
            return None
        self._entries.move_to_end(key)
        return pages

    def put(self, path: Path, pages: list[ExtractedPage]) -> None:
        key = self._key(path)
        self._entries[key] = pages
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()
