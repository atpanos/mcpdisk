from __future__ import annotations

import importlib
import os
import shutil
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from pypdf import PdfWriter

from mcpdisk.cache import ExtractionCache
from mcpdisk.extract import DocumentError, parse_section_spec
from mcpdisk.tools.read_document import read_document
from mcpdisk.tools.read_file import read_file
from mcpdisk.tools.stat_path import stat_path

from .conftest import Tree

read_document_module = importlib.import_module("mcpdisk.tools.read_document")

FIXTURE = Path(__file__).parent / "fixtures" / "mini.pdf"


@pytest.fixture
def pdf(tree: Tree) -> Path:
    target = tree.root / "mini.pdf"
    shutil.copyfile(FIXTURE, target)
    return target


def test_reads_all_pages(pdf: Path, tree: Tree) -> None:
    document = read_document(tree.roots, path="mini.pdf")
    assert document.kind == "pdf"
    assert document.total_sections == 3
    assert [section.index for section in document.sections] == [1, 2, 3]
    assert document.sections[0].label == "S. 1"
    assert "NEEDLE" in document.sections[0].text
    assert "NEEDLE" in document.sections[2].text
    assert document.truncated is False


def test_page_ranges(pdf: Path, tree: Tree) -> None:
    first_two = read_document(tree.roots, path="mini.pdf", sections="1-2")
    assert [section.index for section in first_two.sections] == [1, 2]

    single = read_document(tree.roots, path="mini.pdf", sections="2")
    assert [section.index for section in single.sections] == [2]
    assert "NEEDLE" not in single.sections[0].text

    tail = read_document(tree.roots, path="mini.pdf", sections="3-")
    assert [section.index for section in tail.sections] == [3]


def test_range_beyond_document_is_rejected(pdf: Path, tree: Tree) -> None:
    with pytest.raises(ToolError, match="beyond the document"):
        read_document(tree.roots, path="mini.pdf", sections="9")


def test_max_chars_truncates(pdf: Path, tree: Tree) -> None:
    document = read_document(tree.roots, path="mini.pdf", max_chars=50)
    assert document.truncated is True
    assert document.note is not None and "truncated" in document.note
    assert len(document.sections[0].text) == 50


def test_read_file_rejects_pdf(pdf: Path, tree: Tree) -> None:
    with pytest.raises(ToolError, match="read_document"):
        read_file(tree.roots, path="mini.pdf")


def test_unsupported_file(tree: Tree) -> None:
    with pytest.raises(ToolError, match="Unsupported document type"):
        read_document(tree.roots, path="a.txt")


def test_outside_is_rejected(tree: Tree) -> None:
    with pytest.raises(ToolError, match="outside the allowed roots"):
        read_document(tree.roots, path=str(tree.outside_file))


def test_encrypted_pdf(pdf: Path, tree: Tree) -> None:
    target = tree.root / "locked.pdf"
    writer = PdfWriter()
    writer.append(str(pdf))
    writer.encrypt("secret")
    with target.open("wb") as handle:
        writer.write(handle)

    with pytest.raises(ToolError, match="password-protected"):
        read_document(tree.roots, path="locked.pdf")


def test_corrupt_pdf(tree: Tree) -> None:
    (tree.root / "broken.pdf").write_bytes(b"%PDF-1.4 not really")
    with pytest.raises(ToolError, match="not a valid PDF"):
        read_document(tree.roots, path="broken.pdf")


def test_scanned_pdf_without_text_layer(tree: Tree) -> None:
    target = tree.root / "blank.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.add_blank_page(width=612, height=792)
    with target.open("wb") as handle:
        writer.write(handle)

    document = read_document(tree.roots, path="blank.pdf")
    assert document.sections == []
    assert document.total_sections == 2
    assert document.note is not None and "no text layer" in document.note


def test_cache_avoids_reparsing(pdf: Path, tree: Tree, monkeypatch) -> None:
    calls: list[Path] = []
    real = read_document_module.extract_pdf

    def counting(path: Path):
        calls.append(path)
        return real(path)

    monkeypatch.setattr(read_document_module, "extract_pdf", counting)
    cache = ExtractionCache(max_entries=4)

    read_document(tree.roots, path="mini.pdf", cache=cache)
    read_document(tree.roots, path="mini.pdf", cache=cache)
    assert len(calls) == 1

    os.utime(pdf, ns=(1_000_000_000, 1_000_000_000))
    read_document(tree.roots, path="mini.pdf", cache=cache)
    assert len(calls) == 2


def test_stat_path_reports_pdf(pdf: Path, tree: Tree) -> None:
    entry = stat_path(tree.roots, path="mini.pdf")
    assert entry.content == "binary"
    assert entry.subkind == "pdf"
    assert entry.readable is False


def test_section_parser() -> None:
    assert parse_section_spec("3", 10) == [3]
    assert parse_section_spec("2-5", 10) == [2, 3, 4, 5]
    assert parse_section_spec("5-", 10) == [5, 6, 7, 8, 9, 10]
    assert parse_section_spec("8-99", 10) == [8, 9, 10]

    with pytest.raises(DocumentError):
        parse_section_spec("a", 10)
    with pytest.raises(DocumentError):
        parse_section_spec("0-2", 10)
    with pytest.raises(DocumentError):
        parse_section_spec("5-2", 10)
    with pytest.raises(DocumentError):
        parse_section_spec("1-201", 300)
