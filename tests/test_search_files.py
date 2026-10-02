from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcpdisk.tools.search_files import search_files

from .conftest import Tree


def rel_paths(result, tree: Tree) -> set[str]:
    return {Path(entry.path).relative_to(tree.root).as_posix() for entry in result.matches}


def test_glob_matches_at_any_depth(tree: Tree) -> None:
    result = search_files(tree.roots, pattern="*.py")
    assert rel_paths(result, tree) == {"main.py", "sub/b.py", "sub/main.py", "sub/deep/c.py"}
    assert result.truncated is False
    assert result.stop_reason is None


def test_root_anchored_pattern(tree: Tree) -> None:
    result = search_files(tree.roots, pattern="/main.py")
    assert rel_paths(result, tree) == {"main.py"}


def test_max_depth(tree: Tree) -> None:
    one = search_files(tree.roots, pattern="*.py", max_depth=1)
    assert rel_paths(one, tree) == {"main.py"}

    two = search_files(tree.roots, pattern="*.py", max_depth=2)
    assert rel_paths(two, tree) == {"main.py", "sub/b.py", "sub/main.py"}


def test_hidden_entries(tree: Tree) -> None:
    default = search_files(tree.roots, pattern="*", max_depth=1)
    assert ".hidden" not in rel_paths(default, tree)

    with_hidden = search_files(tree.roots, pattern="*", max_depth=1, include_hidden=True)
    assert ".hidden" in rel_paths(with_hidden, tree)
    # Default ignores still apply.
    assert ".git" not in rel_paths(with_hidden, tree)


def test_default_ignores_are_pruned(tree: Tree) -> None:
    assert rel_paths(search_files(tree.roots, pattern="index.js"), tree) == set()
    assert rel_paths(search_files(tree.roots, pattern="out.txt"), tree) == set()
    assert rel_paths(search_files(tree.roots, pattern="config", max_depth=3), tree) == set()


def test_custom_ignore(tree: Tree) -> None:
    without = search_files(tree.roots, pattern="*.min.js")
    assert rel_paths(without, tree) == {"app.min.js", "sub/app.min.js"}

    with_ignore = search_files(tree.roots, pattern="*.min.js", ignore=["*.min.js"])
    assert rel_paths(with_ignore, tree) == set()


def test_invalid_ignore_pattern(tree: Tree) -> None:
    with pytest.raises(ToolError, match="Invalid ignore pattern"):
        search_files(tree.roots, pattern="*", ignore=["!"])


def test_symlink_is_returned_but_not_followed(tree: Tree) -> None:
    result = search_files(tree.roots, pattern="link-out.txt")
    assert result.returned == 1
    entry = result.matches[0]
    assert entry.kind == "symlink"
    assert entry.symlink_target == str(tree.outside_file)

    everything = search_files(tree.roots, pattern="*", max_depth=4)
    assert "escape-dir" in rel_paths(everything, tree)
    assert not any(path.startswith("escape-dir/") for path in rel_paths(everything, tree))
    assert "leak.py" not in rel_paths(everything, tree)


def test_symlinked_directory_can_be_searched_explicitly(tree: Tree) -> None:
    result = search_files(tree.roots, pattern="*.py", path="link-sub")
    assert rel_paths(result, tree) == {
        "sub/b.py",
        "sub/main.py",
        "sub/deep/c.py",
    }


def test_symlink_to_outside_is_rejected_as_start(tree: Tree) -> None:
    with pytest.raises(ToolError, match="outside the allowed roots"):
        search_files(tree.roots, pattern="*", path="escape-dir")


def test_limit_stops_the_search(tree: Tree) -> None:
    result = search_files(tree.roots, pattern="*.py", limit=2)
    assert result.returned == 2
    assert result.truncated is True
    assert result.stop_reason == "limit"


def test_max_entries_stops_the_search(tree: Tree) -> None:
    result = search_files(tree.roots, pattern="*", max_entries=3)
    assert result.scanned == 3
    assert result.truncated is True
    assert result.stop_reason == "max_entries"


def test_timeout_stops_the_search(tree: Tree) -> None:
    result = search_files(tree.roots, pattern="*", timeout_s=0.0)
    assert result.returned == 0
    assert result.truncated is True
    assert result.stop_reason == "timeout"


def test_empty_pattern(tree: Tree) -> None:
    with pytest.raises(ToolError, match="pattern must not be empty"):
        search_files(tree.roots, pattern="   ")


def test_invalid_pattern(tree: Tree) -> None:
    with pytest.raises(ToolError, match="Invalid glob pattern"):
        search_files(tree.roots, pattern="!")


def test_outside_start_is_rejected(tree: Tree) -> None:
    with pytest.raises(ToolError, match="outside the allowed roots"):
        search_files(tree.roots, pattern="*", path=str(tree.outside))


def test_file_as_start_is_rejected(tree: Tree) -> None:
    with pytest.raises(ToolError, match="Not a directory"):
        search_files(tree.roots, pattern="*", path="a.txt")


def test_missing_start_is_rejected(tree: Tree) -> None:
    with pytest.raises(ToolError, match="does not exist"):
        search_files(tree.roots, pattern="*", path="nope")


def test_sort_by_size(tree: Tree) -> None:
    (tree.root / "sort-a.txt").write_bytes(b"aaa")
    (tree.root / "sort-b.txt").write_bytes(b"b")
    (tree.root / "sort-c.txt").write_bytes(b"ccccc")

    result = search_files(tree.roots, pattern="sort-*", sort="size_desc")
    assert [entry.name for entry in result.matches] == ["sort-c.txt", "sort-a.txt", "sort-b.txt"]


def test_sort_by_mtime(tree: Tree) -> None:
    now = time.time()
    paths = {}
    for name, age in (("sort-a.txt", 10), ("sort-b.txt", 300), ("sort-c.txt", 100)):
        path = tree.root / name
        path.write_text(name)
        os.utime(path, (now - age, now - age))
        paths[name] = path

    result = search_files(tree.roots, pattern="sort-*", sort="mtime_desc")
    assert [entry.name for entry in result.matches] == ["sort-a.txt", "sort-c.txt", "sort-b.txt"]


def test_sort_by_name_is_default(tree: Tree) -> None:
    result = search_files(tree.roots, pattern="*.py")
    names = [(entry.name.lower(), entry.path) for entry in result.matches]
    assert names == sorted(names)


def test_unreadable_directory_is_skipped(tree: Tree) -> None:
    if os.geteuid() == 0:
        pytest.skip("permission checks do not apply to root")

    locked = tree.root / "sub" / "deep"
    locked.chmod(0o000)
    try:
        result = search_files(tree.roots, pattern="*.py")
    finally:
        locked.chmod(0o755)

    assert result.skipped == 1
    assert "sub/b.py" in rel_paths(result, tree)
    assert "sub/deep/c.py" not in rel_paths(result, tree)


def test_paths_are_absolute_and_inside_root(tree: Tree) -> None:
    result = search_files(tree.roots, pattern="*.py")
    for entry in result.matches:
        path = Path(entry.path)
        assert path.is_absolute()
        assert tree.root in path.parents
