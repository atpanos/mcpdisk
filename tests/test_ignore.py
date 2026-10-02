from __future__ import annotations

import pytest

from mcpdisk.ignore import DEFAULT_IGNORED_DIRS, IgnoreRules, InvalidPattern


def test_default_directories_are_pruned() -> None:
    rules = IgnoreRules()
    for name in sorted(DEFAULT_IGNORED_DIRS):
        assert rules.match(name, is_dir=True) is True
        # Same name as a regular file is not pruned.
        assert rules.match(name, is_dir=False) is False


def test_no_patterns_means_no_custom_matches() -> None:
    rules = IgnoreRules()
    assert rules.match("src/app.py", is_dir=False) is False
    assert rules.match("src/cache", is_dir=True) is False


def test_file_pattern() -> None:
    rules = IgnoreRules(["*.min.js"])
    assert rules.match("app.min.js", is_dir=False) is True
    assert rules.match("sub/app.min.js", is_dir=False) is True
    assert rules.match("app.js", is_dir=False) is False


def test_directory_pattern_requires_directory() -> None:
    rules = IgnoreRules(["cache/"])
    assert rules.match("cache", is_dir=True) is True
    assert rules.match("cache", is_dir=False) is False
    assert rules.match("cache/data.bin", is_dir=False) is True
    assert rules.match("sub/cache", is_dir=True) is True


def test_root_anchored_pattern() -> None:
    rules = IgnoreRules(["/generated"])
    assert rules.match("generated", is_dir=True) is True
    assert rules.match("sub/generated", is_dir=True) is False


def test_negation_is_supported() -> None:
    rules = IgnoreRules(["*.log", "!keep.log"])
    assert rules.match("debug.log", is_dir=False) is True
    assert rules.match("keep.log", is_dir=False) is False


def test_invalid_pattern_is_rejected() -> None:
    with pytest.raises(InvalidPattern):
        IgnoreRules(["!"])


def test_blank_patterns_are_ignored() -> None:
    rules = IgnoreRules(["", "   "])
    assert rules.match("a.txt", is_dir=False) is False
