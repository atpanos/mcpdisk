"""In-memory LRU cache for document extraction.

Extraction is the expensive part of reading a document; the key includes mtime
and size so a modified file is re-parsed automatically. Some extractors have
variants (PPTX with or without speaker notes), which the key also covers.
"""

from __future__ import annotations

import os
from collections import OrderedDict
from pathlib import Path

from .extract import EXTRACTOR_VERSION, ExtractedDocument

CacheKey = tuple[str, int, int, int, str]


class ExtractionCache:
    """Small LRU cache keyed by realpath, mtime, size, version and variant."""

    __slots__ = ("_entries", "_max_entries")

    def __init__(self, max_entries: int = 32) -> None:
        self._max_entries = max(1, max_entries)
        self._entries: OrderedDict[CacheKey, ExtractedDocument] = OrderedDict()

    def _key(self, path: Path, variant: str) -> CacheKey:
        info = os.stat(path)
        return (str(path), info.st_mtime_ns, info.st_size, EXTRACTOR_VERSION, variant)

    def get(self, path: Path, variant: str = "") -> ExtractedDocument | None:
        key = self._key(path, variant)
        document = self._entries.get(key)
        if document is None:
            return None
        self._entries.move_to_end(key)
        return document

    def put(self, path: Path, document: ExtractedDocument, variant: str = "") -> None:
        key = self._key(path, variant)
        self._entries[key] = document
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()
