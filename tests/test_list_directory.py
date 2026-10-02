from __future__ import annotations

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcpdisk.tools.list_directory import list_directory

from .conftest import Tree


def names(result) -> list[str]:
    return [entry.name for entry in result.entries]


def test_depth_one_lists_only_top_level(tree: Tree) -> None:
    result = list_directory(tree.roots, path=".")
    assert "b.py" not in names(result)
    assert "a.txt" in names(result)
    assert result.truncated is False


def test_depth_two_includes_nested_files(tree: Tree) -> None:
    result = list_directory(tree.roots, depth=2)
    assert "b.py" in names(result)
    assert result.returned == len(result.entries)


def test_hidden_entries_are_skipped_by_default(tree: Tree) -> None:
    assert ".hidden" not in names(list_directory(tree.roots))
    assert ".git" not in names(list_directory(tree.roots))


def test_hidden_entries_can_be_included(tree: Tree) -> None:
    result = list_directory(tree.roots, depth=2, include_hidden=True)
    assert ".hidden" in names(result)
    assert "config" in names(result)


def test_directories_sort_first(tree: Tree) -> None:
    result = list_directory(tree.roots)
    first = result.entries[:3]
    assert all(entry.kind == "dir" for entry in first)
    assert [entry.name for entry in first] == ["build", "node_modules", "sub"]


def test_limit_truncates(tree: Tree) -> None:
    result = list_directory(tree.roots, limit=2)
    assert result.returned == 2
    assert result.truncated is True
    assert result.limit == 2


def test_depth_and_limit_are_clamped(tree: Tree) -> None:
    shallow = list_directory(tree.roots, depth=0, limit=0)
    assert shallow.limit == 1
    assert len(shallow.entries) == 1


def test_symlink_is_reported_not_followed(tree: Tree) -> None:
    result = list_directory(tree.roots)
    links = {entry.name: entry for entry in result.entries if entry.kind == "symlink"}
    assert links["link-out.txt"].symlink_target == str(tree.outside_file)
    # link-sub points to a directory but must not be descended into.
    assert links["link-sub"].symlink_target == str(tree.subdir)
    assert "b.py" not in names(result)


def test_listing_has_absolute_paths_and_no_content_classification(tree: Tree) -> None:
    result = list_directory(tree.roots)
    assert all(entry.path.startswith(str(tree.root)) for entry in result.entries)
    assert all(entry.content is None for entry in result.entries)


def test_outside_path_is_rejected(tree: Tree) -> None:
    with pytest.raises(ToolError, match="outside the allowed roots"):
        list_directory(tree.roots, path=str(tree.outside))


def test_parent_escape_is_rejected(tree: Tree) -> None:
    with pytest.raises(ToolError, match="outside the allowed roots"):
        list_directory(tree.roots, path="../outside")


def test_missing_path_reports_clearly(tree: Tree) -> None:
    with pytest.raises(ToolError, match="does not exist"):
        list_directory(tree.roots, path="nope")


def test_file_instead_of_directory_reports_clearly(tree: Tree) -> None:
    with pytest.raises(ToolError, match="Not a directory"):
        list_directory(tree.roots, path="a.txt")


def test_symlink_to_inside_directory_can_be_listed(tree: Tree) -> None:
    result = list_directory(tree.roots, path=str(tree.dir_link))
    assert [entry.name for entry in result.entries] == ["deep", "app.min.js", "b.py", "main.py"]


def test_symlink_to_outside_directory_is_rejected_as_start(tree: Tree) -> None:
    with pytest.raises(ToolError, match="outside the allowed roots"):
        list_directory(tree.roots, path=str(tree.escape_dir))
