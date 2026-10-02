"""Ignore rules for directory walks.

Two layers:

* fixed directory names that are always pruned (VCS metadata, caches, virtual
  environments, build output);
* optional user patterns with gitignore semantics, matched against the path
  relative to the walk root.
"""

from __future__ import annotations

from collections.abc import Sequence

from pathspec import GitIgnoreSpec
from pathspec.patterns.gitignore.base import GitIgnorePatternError

DEFAULT_IGNORED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "dist",
        "build",
        "target",
        ".venv",
        "venv",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
    }
)


class InvalidPattern(ValueError):
    """A user-supplied ignore pattern could not be parsed."""


class IgnoreRules:
    """Fixed directory defaults plus optional gitignore-style patterns."""

    __slots__ = ("_spec",)

    def __init__(self, patterns: Sequence[str] | None = None) -> None:
        cleaned = [part.strip() for part in (patterns or []) if part and part.strip()]
        try:
            self._spec = GitIgnoreSpec.from_lines(cleaned)
        except GitIgnorePatternError as exc:
            raise InvalidPattern(f"Invalid ignore pattern: {exc}") from None

    def match(self, rel_path: str, *, is_dir: bool) -> bool:
        """Return True when the entry should be pruned."""
        name = rel_path.rsplit("/", 1)[-1]
        if is_dir and name in DEFAULT_IGNORED_DIRS:
            return True
        if self._spec.match_file(rel_path):
            return True
        # Gitignore directory patterns ("build/") only match with a trailing
        # slash when the entry itself is the directory.
        return is_dir and self._spec.match_file(rel_path + "/")
