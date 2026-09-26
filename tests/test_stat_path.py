from __future__ import annotations

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcpdisk.tools.stat_path import stat_path

from .conftest import Tree


def test_text_file(tree: Tree) -> None:
    entry = stat_path(tree.roots, path="a.txt")
    assert entry.kind == "file"
    assert entry.content == "text"
    assert entry.size == len("hello\nworld\n")
    assert entry.mode.startswith("-")
    assert entry.mtime.endswith("+00:00")


def test_binary_file(tree: Tree) -> None:
    entry = stat_path(tree.roots, path="bin.dat")
    assert entry.content == "binary"


def test_empty_file(tree: Tree) -> None:
    entry = stat_path(tree.roots, path="empty.txt")
    assert entry.content == "empty"


def test_directory(tree: Tree) -> None:
    entry = stat_path(tree.roots, path="sub")
    assert entry.kind == "dir"
    assert entry.size == 0
    assert entry.content is None


def test_symlink_reports_target_without_following(tree: Tree) -> None:
    entry = stat_path(tree.roots, path="link-out.txt")
    assert entry.kind == "symlink"
    assert entry.symlink_target == str(tree.outside_file)
    assert entry.content is None


def test_outside_path_is_rejected(tree: Tree) -> None:
    with pytest.raises(ToolError, match="outside the allowed roots"):
        stat_path(tree.roots, path=str(tree.outside_file))


def test_missing_path(tree: Tree) -> None:
    with pytest.raises(ToolError, match="does not exist"):
        stat_path(tree.roots, path="nope.txt")
