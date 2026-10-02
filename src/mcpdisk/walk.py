"""Bounded, symlink-safe directory walker.

The walker yields every entry below a root (directories and files), in
directory-first alphabetical order, depth-first. Symlinks are yielded but
never followed. Traversal stops on entry count or timeout and records why.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .ignore import IgnoreRules

StopReason = Literal["max_entries", "timeout"]

MAX_DEPTH_HARD = 32
DEFAULT_MAX_ENTRIES = 200_000


@dataclass(frozen=True, slots=True)
class WalkOptions:
    max_depth: int = 8
    include_hidden: bool = False
    max_entries: int = DEFAULT_MAX_ENTRIES
    timeout_s: float = 15.0


@dataclass(slots=True)
class WalkState:
    """Mutable counters shared with the caller."""

    scanned: int = 0
    skipped: int = 0
    stop_reason: StopReason | None = None


def walk(
    root: Path,
    rules: IgnoreRules,
    options: WalkOptions,
    state: WalkState,
) -> Iterator[Path]:
    """Yield entries below ``root``.

    ``root`` must be an absolute, resolved directory. Callers are expected to
    stop consuming when they have enough results; the walker stays lazy.
    """
    if options.max_depth <= 0:
        depth_limit = MAX_DEPTH_HARD
    else:
        depth_limit = min(options.max_depth, MAX_DEPTH_HARD)
    deadline = time.monotonic() + max(options.timeout_s, 0.0)

    stack: list[tuple[Path, int]] = [(root, 1)]

    while stack:
        if time.monotonic() >= deadline:
            state.stop_reason = "timeout"
            return

        current, level = stack.pop()
        try:
            with os.scandir(current) as iterator:
                items = list(iterator)
        except OSError:
            # Permission denied, vanished directory, I/O error: skip and count.
            state.skipped += 1
            continue

        items.sort(key=lambda item: (not item.is_dir(follow_symlinks=False), item.name.lower()))

        subdirs: list[tuple[Path, int]] = []
        for item in items:
            if state.scanned >= options.max_entries:
                state.stop_reason = "max_entries"
                return
            state.scanned += 1

            if not options.include_hidden and item.name.startswith("."):
                continue

            path = Path(item.path)
            is_dir = item.is_dir(follow_symlinks=False)
            rel = path.relative_to(root).as_posix()
            if rules.match(rel, is_dir=is_dir):
                continue

            yield path

            if is_dir and level < depth_limit:
                subdirs.append((path, level + 1))

        # Reversed so the first subdirectory is walked next.
        stack.extend(reversed(subdirs))
