"""Allowlist of filesystem roots and safe path resolution.

Two resolution modes:

* ``resolve``        — follows the final component. Use before opening a file.
* ``resolve_entry``  — does not follow the final component. Use for listings
                       and metadata, so a symlink itself can be inspected.

Both modes resolve every parent component, so ``..`` and symlinked
directories cannot escape the allowlist.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class PathOutsideRoots(Exception):
    """The requested path is not inside any allowed root."""

    def __init__(self, requested: str, roots: tuple[Path, ...]) -> None:
        self.requested = requested
        self.roots = roots
        allowed = ", ".join(str(root) for root in roots)
        super().__init__(f"Path {requested!r} is outside the allowed roots ({allowed})")


@dataclass(frozen=True, slots=True)
class Roots:
    """Immutable, normalized allowlist."""

    paths: tuple[Path, ...]

    def __post_init__(self) -> None:
        if not self.paths:
            raise ValueError("Roots requires at least one path")
        normalized = tuple(dict.fromkeys(Path(os.path.realpath(p)) for p in self.paths))
        object.__setattr__(self, "paths", normalized)

    @property
    def display(self) -> str:
        return os.pathsep.join(str(p) for p in self.paths)

    def __contains__(self, path: object) -> bool:
        if not isinstance(path, Path):
            return False
        return any(path == root or root in path.parents for root in self.paths)

    def _absolute(self, requested: str | os.PathLike[str]) -> Path:
        raw = os.fspath(requested).strip() or "."
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = self.paths[0] / path
        return path

    def resolve(self, requested: str | os.PathLike[str]) -> Path:
        """Resolve a path for opening; the final symlink is followed."""
        path = self._absolute(requested)
        resolved = Path(os.path.realpath(path))
        self._require_inside(resolved, os.fspath(requested))
        return resolved

    def resolve_entry(self, requested: str | os.PathLike[str]) -> Path:
        """Resolve a path for listing/metadata; the final symlink is kept."""
        path = self._absolute(requested)
        if path.name in ("", ".", ".."):
            resolved = Path(os.path.realpath(path))
        else:
            resolved = Path(os.path.realpath(path.parent)) / path.name
        self._require_inside(resolved, os.fspath(requested))
        return resolved

    def _require_inside(self, resolved: Path, requested: str) -> None:
        if resolved not in self:
            raise PathOutsideRoots(requested, self.paths)
