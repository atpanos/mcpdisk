from __future__ import annotations

import importlib
import shutil
from pathlib import Path

import pytest
from pypdf import PdfWriter

from mcpdisk.cache import ExtractionCache
from mcpdisk.tools.search_content import search_content

from .conftest import Tree

search_content_module = importlib.import_module("mcpdisk.tools.search_content")

FIXTURE = Path(__file__).parent / "fixtures" / "mini.pdf"


def copy_fixture(tree: Tree, name: str = "mini.pdf") -> Path:
    target = tree.root / name
    shutil.copyfile(FIXTURE, target)
    return target


async def test_pdf_pages_are_searched(tree: Tree) -> None:
    copy_fixture(tree)

    result = await search_content(tree.roots, pattern="NEEDLE", include_documents=True)
    document_matches = {
        (Path(match.path).name, match.page) for match in result.matches if match.page is not None
    }
    assert document_matches == {("mini.pdf", 1), ("mini.pdf", 3)}
    assert result.documents_scanned == 1
    assert result.documents_skipped == 0


async def test_documents_are_off_by_default(tree: Tree) -> None:
    copy_fixture(tree)

    result = await search_content(tree.roots, pattern="NEEDLE")
    assert result.matches == []
    assert result.documents_scanned == 0
    assert result.files_skipped_binary >= 1


async def test_document_matches_content_fields(tree: Tree) -> None:
    copy_fixture(tree)

    result = await search_content(tree.roots, pattern="Alpha", include_documents=True)
    match = result.matches[0]
    assert match.page == 1
    assert match.line == 1
    assert match.column == 1
    assert "Alpha report" in match.text


async def test_scanned_pdf_is_skipped(tree: Tree) -> None:
    target = tree.root / "blank.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    with target.open("wb") as handle:
        writer.write(handle)

    result = await search_content(tree.roots, pattern="anything", include_documents=True)
    assert result.matches == []
    assert result.documents_skipped == 1


async def test_document_extraction_is_cached(tree: Tree, monkeypatch) -> None:
    copy_fixture(tree)
    calls: list[Path] = []
    real = search_content_module.extract_pdf

    def counting(path: Path):
        calls.append(path)
        return real(path)

    monkeypatch.setattr(search_content_module, "extract_pdf", counting)
    cache = ExtractionCache(max_entries=4)

    await search_content(tree.roots, pattern="NEEDLE", include_documents=True, cache=cache)
    await search_content(tree.roots, pattern="NEEDLE", include_documents=True, cache=cache)
    assert len(calls) == 1


async def test_file_glob_applies_to_documents(tree: Tree) -> None:
    copy_fixture(tree)

    matching = await search_content(
        tree.roots, pattern="NEEDLE", include_documents=True, file_glob="*.pdf"
    )
    assert matching.documents_scanned == 1

    other = await search_content(
        tree.roots, pattern="NEEDLE", include_documents=True, file_glob="*.py"
    )
    assert other.documents_scanned == 0


async def test_max_results_covers_documents(tree: Tree) -> None:
    copy_fixture(tree)

    result = await search_content(
        tree.roots, pattern="NEEDLE", include_documents=True, max_results=1
    )
    assert len(result.matches) == 1
    assert result.stop_reason == "max_results"
    assert result.truncated is True


async def test_broken_pdf_is_counted(tree: Tree) -> None:
    (tree.root / "broken.pdf").write_bytes(b"%PDF-1.4 broken")

    result = await search_content(tree.roots, pattern="x", include_documents=True)
    assert result.documents_skipped == 1
    assert result.documents_scanned == 0


@pytest.mark.parametrize("max_documents", [0, 1])
async def test_document_cap(tree: Tree, max_documents: int) -> None:
    copy_fixture(tree, "a.pdf")
    copy_fixture(tree, "b.pdf")

    result = await search_content(
        tree.roots,
        pattern="NEEDLE",
        include_documents=True,
        max_documents=max_documents,
    )
    if max_documents == 0:
        assert result.documents_scanned == 0
        assert result.stop_reason == "max_documents"
    else:
        assert result.documents_scanned == 1
        assert result.stop_reason == "max_documents"
