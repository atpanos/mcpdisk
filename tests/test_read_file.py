from __future__ import annotations

import codecs
import os

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcpdisk.tools.read_file import read_file

from .conftest import Tree


def test_reads_whole_file_with_line_numbers(tree: Tree) -> None:
    result = read_file(tree.roots, path="a.txt")
    assert result.encoding == "utf-8"
    assert result.start_line == 1
    assert result.end_line == 2
    assert result.total_lines == 2
    assert result.truncated is False
    assert result.text == "     1\thello\n     2\tworld"


def test_reads_line_range(tree: Tree) -> None:
    result = read_file(tree.roots, path="a.txt", start_line=2, end_line=2)
    assert result.text == "     2\tworld"
    assert result.start_line == 2
    assert result.end_line == 2
    assert result.total_lines == 2


def test_end_line_past_eof_is_clipped(tree: Tree) -> None:
    result = read_file(tree.roots, path="a.txt", start_line=2, end_line=99)
    assert result.end_line == 2
    assert result.text == "     2\tworld"
    assert result.truncated is False


def test_start_line_beyond_eof_returns_empty_with_note(tree: Tree) -> None:
    result = read_file(tree.roots, path="a.txt", start_line=10)
    assert result.text == ""
    assert result.end_line == 0
    assert result.total_lines == 2
    assert result.note is not None and "beyond" in result.note


def test_start_line_zero_is_clamped(tree: Tree) -> None:
    result = read_file(tree.roots, path="a.txt", start_line=0)
    assert result.start_line == 1
    assert result.text.startswith("     1\t")


def test_crlf_and_lf_have_same_line_count(tree: Tree) -> None:
    crlf = tree.root / "crlf.txt"
    crlf.write_bytes(b"one\r\ntwo\r\nthree\r\n")
    lf = tree.root / "lf.txt"
    lf.write_bytes(b"one\ntwo\nthree\n")

    crlf_result = read_file(tree.roots, path="crlf.txt")
    lf_result = read_file(tree.roots, path="lf.txt")
    assert crlf_result.total_lines == lf_result.total_lines == 3
    assert "\r" not in crlf_result.text
    assert crlf_result.text == lf_result.text


def test_utf8_bom_is_stripped_and_reported(tree: Tree) -> None:
    path = tree.root / "bom.txt"
    path.write_bytes(codecs.BOM_UTF8 + "Grüße\n".encode())

    result = read_file(tree.roots, path="bom.txt")
    assert result.encoding == "utf-8-sig"
    assert result.text == "     1\tGrüße"


def test_cp1252_fallback(tree: Tree) -> None:
    path = tree.root / "latin.txt"
    path.write_bytes("Grüße\n".encode("cp1252"))

    result = read_file(tree.roots, path="latin.txt")
    assert result.encoding == "cp1252"
    assert "Grüße" in result.text


def test_empty_file(tree: Tree) -> None:
    result = read_file(tree.roots, path="empty.txt")
    assert result.total_lines == 0
    assert result.text == ""
    assert result.end_line == 0
    assert result.note == "File is empty"


def test_binary_file_is_rejected(tree: Tree) -> None:
    with pytest.raises(ToolError, match="binary file"):
        read_file(tree.roots, path="bin.dat")


def test_directory_is_rejected(tree: Tree) -> None:
    with pytest.raises(ToolError, match="Not a file"):
        read_file(tree.roots, path="sub")


def test_symlink_to_outside_is_rejected(tree: Tree) -> None:
    with pytest.raises(ToolError, match="outside the allowed roots"):
        read_file(tree.roots, path="link-out.txt")


def test_fifo_is_rejected_without_blocking(tree: Tree) -> None:
    fifo = tree.root / "pipe"
    os.mkfifo(fifo)
    with pytest.raises(ToolError, match="Not a regular file"):
        read_file(tree.roots, path="pipe")


def test_byte_limit_truncates_and_hides_total_lines(tree: Tree) -> None:
    path = tree.root / "big.txt"
    path.write_text("\n".join(f"line {number:04d} " + "x" * 20 for number in range(500)) + "\n")

    result = read_file(tree.roots, path="big.txt", max_bytes=1024)
    assert result.truncated is True
    assert result.total_lines is None
    assert result.end_line > 0
    # Only complete lines are decoded.
    assert not result.text.endswith("\ufffd")


def test_long_lines_are_capped(tree: Tree) -> None:
    path = tree.root / "long.txt"
    path.write_text("x" * 5000 + "\n")

    result = read_file(tree.roots, path="long.txt")
    assert "…" in result.text
    assert len(result.text.splitlines()[0]) <= 2010


def test_line_numbers_align(tree: Tree) -> None:
    result = read_file(tree.roots, path="a.txt", start_line=2)
    assert result.text.split("\t", 1)[0] == "     2"


def test_missing_file(tree: Tree) -> None:
    with pytest.raises(ToolError, match="does not exist"):
        read_file(tree.roots, path="nope.txt")
