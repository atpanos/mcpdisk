from __future__ import annotations

import os
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcpdisk.tools.search_content import search_content

from .conftest import Tree


def rel(result, tree: Tree) -> set[tuple[str, int]]:
    return {
        (Path(match.path).relative_to(tree.root).as_posix(), match.line) for match in result.matches
    }


async def test_literal_search(tree: Tree) -> None:
    result = await search_content(tree.roots, pattern="hello")
    assert rel(result, tree) == {("a.txt", 1)}
    match = result.matches[0]
    assert match.column == 1
    assert match.text == "hello"
    assert result.truncated is False
    assert result.stop_reason is None


async def test_case_insensitive_by_default(tree: Tree) -> None:
    insensitive = await search_content(tree.roots, pattern="HELLO")
    assert rel(insensitive, tree) == {("a.txt", 1)}

    sensitive = await search_content(tree.roots, pattern="HELLO", case_sensitive=True)
    assert rel(sensitive, tree) == set()


async def test_regex_search(tree: Tree) -> None:
    result = await search_content(tree.roots, pattern=r"w(or)ld", is_regex=True)
    assert rel(result, tree) == {("a.txt", 2)}
    assert result.matches[0].column == 1


async def test_invalid_regex(tree: Tree) -> None:
    with pytest.raises(ToolError, match="Invalid regular expression"):
        await search_content(tree.roots, pattern="(", is_regex=True)


async def test_empty_and_too_long_patterns(tree: Tree) -> None:
    with pytest.raises(ToolError, match="must not be empty"):
        await search_content(tree.roots, pattern="  ")
    with pytest.raises(ToolError, match="too long"):
        await search_content(tree.roots, pattern="x" * 501)
    with pytest.raises(ToolError, match="line breaks"):
        await search_content(tree.roots, pattern="a\nb")


async def test_context_lines(tree: Tree) -> None:
    (tree.root / "ctx.txt").write_text("one\ntwo\nthree\nfour\nfive\n")

    result = await search_content(tree.roots, pattern="three", context_lines=2)
    match = result.matches[0]
    assert match.before == ["one", "two"]
    assert match.after == ["four", "five"]


async def test_context_at_file_edges(tree: Tree) -> None:
    (tree.root / "ctx.txt").write_text("one\ntwo\nthree\n")

    first = await search_content(tree.roots, pattern="one", context_lines=2)
    assert first.matches[0].before == []
    assert first.matches[0].after == ["two", "three"]

    last = await search_content(tree.roots, pattern="three", context_lines=2)
    assert last.matches[0].before == ["one", "two"]
    assert last.matches[0].after == []


async def test_binary_files_are_skipped(tree: Tree) -> None:
    result = await search_content(tree.roots, pattern="binary")
    assert rel(result, tree) == set()
    assert result.files_skipped_binary >= 1


async def test_file_glob_restricts_the_search(tree: Tree) -> None:
    (tree.root / "needle.py").write_text("NEEDLE\n")
    (tree.root / "needle.txt").write_text("NEEDLE\n")

    result = await search_content(tree.roots, pattern="NEEDLE", file_glob="*.py")
    assert rel(result, tree) == {("needle.py", 1)}


async def test_invalid_file_glob(tree: Tree) -> None:
    with pytest.raises(ToolError, match="Invalid file_glob"):
        await search_content(tree.roots, pattern="x", file_glob="!")


async def test_no_matches_is_not_an_error(tree: Tree) -> None:
    result = await search_content(tree.roots, pattern="definitely-not-there")
    assert result.matches == []
    assert result.truncated is False
    assert result.files_scanned > 0


async def test_absolute_paths_and_one_based_lines(tree: Tree) -> None:
    result = await search_content(tree.roots, pattern="world")
    match = result.matches[0]
    assert Path(match.path).is_absolute()
    assert match.line == 2
    assert match.column == 1


async def test_max_results_stops_the_search(tree: Tree) -> None:
    for number in range(5):
        (tree.root / f"hit-{number}.txt").write_text("needle\n")

    result = await search_content(tree.roots, pattern="needle", max_results=2)
    assert len(result.matches) == 2
    assert result.truncated is True
    assert result.stop_reason == "max_results"


async def test_max_files_stops_the_search(tree: Tree) -> None:
    result = await search_content(tree.roots, pattern="hello", max_files=1)
    assert result.truncated is True
    assert result.stop_reason == "max_files"


async def test_timeout_stops_the_search(tree: Tree) -> None:
    result = await search_content(tree.roots, pattern="hello", timeout_s=0.0)
    assert result.matches == []
    assert result.files_scanned == 0
    assert result.truncated is True
    assert result.stop_reason == "timeout"


async def test_large_files_are_skipped(tree: Tree) -> None:
    (tree.root / "large.txt").write_bytes(b"needle\n" + b"x" * 2000)

    result = await search_content(tree.roots, pattern="needle", max_file_bytes=1024)
    assert rel(result, tree) == set()
    assert result.files_skipped_large >= 1


async def test_regex_timeout_is_contained(tree: Tree) -> None:
    (tree.root / "boom.txt").write_text("a" * 20_000 + "b\n")
    (tree.root / "safe.txt").write_text("baaa\n")

    result = await search_content(
        tree.roots,
        pattern=r"(a+)+$",
        is_regex=True,
        max_file_bytes=1024 * 1024,
    )
    assert result.regex_timeouts == 1
    assert rel(result, tree) == {("safe.txt", 1)}
    assert result.truncated is False


async def test_unreadable_file_is_skipped(tree: Tree) -> None:
    if os.geteuid() == 0:
        pytest.skip("permission checks do not apply to root")

    locked = tree.root / "locked.txt"
    locked.write_text("hello\n")
    locked.chmod(0o000)
    try:
        result = await search_content(tree.roots, pattern="hello")
    finally:
        locked.chmod(0o644)

    assert result.files_skipped_error == 1
    assert rel(result, tree) == {("a.txt", 1)}


async def test_symlinks_are_not_followed(tree: Tree) -> None:
    result = await search_content(tree.roots, pattern="outside")
    assert result.matches == []
    assert all("link-out" not in match.path for match in result.matches)


async def test_outside_start_is_rejected(tree: Tree) -> None:
    with pytest.raises(ToolError, match="outside the allowed roots"):
        await search_content(tree.roots, pattern="x", path=str(tree.outside))


async def test_file_as_start_is_rejected(tree: Tree) -> None:
    with pytest.raises(ToolError, match="Not a directory"):
        await search_content(tree.roots, pattern="x", path="a.txt")


async def test_one_result_per_line(tree: Tree) -> None:
    (tree.root / "twice.txt").write_text("needle needle needle\n")
    result = await search_content(tree.roots, pattern="needle", file_glob="twice.txt")
    assert len(result.matches) == 1
    assert result.matches[0].line == 1


async def test_context_lines_are_clamped(tree: Tree) -> None:
    (tree.root / "ctx.txt").write_text("one\ntwo\nthree\n")
    result = await search_content(tree.roots, pattern="two", context_lines=99)
    assert result.matches[0].before == ["one"]
