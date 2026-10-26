from __future__ import annotations

from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcpdisk.extract import DocumentError, parse_section_spec
from mcpdisk.tools.read_document import read_document
from mcpdisk.tools.search_content import search_content
from mcpdisk.tools.stat_path import stat_path

from .conftest import Tree

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def make_docx(path: Path, *, paragraphs: int = 0, token: str | None = None) -> None:
    from docx import Document as DocxDocument

    document = DocxDocument()
    document.add_heading("Installation", level=1)
    document.add_paragraph("First paragraph")
    if token:
        document.add_paragraph(f"Contains the {token} marker")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "A"
    table.cell(0, 1).text = "B"
    table.cell(1, 0).text = "C"
    table.cell(1, 1).text = "D"
    for number in range(paragraphs):
        document.add_paragraph(f"Paragraph {number:03d}")
    document.save(path)


def make_pptx(path: Path, *, token: str | None = None) -> None:
    from pptx import Presentation

    presentation = Presentation()
    first = presentation.slides.add_slide(presentation.slide_layouts[5])
    first.shapes.title.text = "Slide one"
    first.notes_slide.notes_text_frame.text = "speaker note"
    if token:
        box = first.shapes.add_textbox(0, 0, 100, 100)
        box.text_frame.text = token
    presentation.slides.add_slide(presentation.slide_layouts[6])
    presentation.save(path)


def make_xlsx(path: Path, *, token: str | None = None) -> None:
    from openpyxl import Workbook

    workbook = Workbook()
    data = workbook.active
    data.title = "Data"
    data.append(["name", "qty"])
    data.append(["apple", 3])
    data.append(["pear", 5])
    if token:
        data.append([token, 0])

    hidden = workbook.create_sheet("Secret")
    hidden["A1"] = "hidden value"
    hidden.sheet_state = "hidden"

    wide = workbook.create_sheet("Wide")
    wide.append([f"c{number}" for number in range(1, 61)])

    long = workbook.create_sheet("Long")
    for number in range(600):
        long.append([number])

    workbook.save(path)


# ---------------------------------------------------------------- DOCX


def test_docx_sections(tree: Tree) -> None:
    make_docx(tree.root / "report.docx")
    document = read_document(tree.roots, path="report.docx")

    assert document.kind == "docx"
    assert document.total_sections == 1
    section = document.sections[0]
    assert section.label == "Blocks 1-3 - Installation"
    assert "First paragraph" in section.text
    assert "A\tB" in section.text


def test_docx_multiple_sections(tree: Tree) -> None:
    make_docx(tree.root / "long.docx", paragraphs=90)
    document = read_document(tree.roots, path="long.docx")

    assert [section.label for section in document.sections][:2] == [
        "Blocks 1-40 - Installation",
        "Blocks 41-80 - Installation",
    ]
    assert len(document.sections) == 3

    second = read_document(tree.roots, path="long.docx", sections="2")
    assert len(second.sections) == 1
    assert second.sections[0].index == 2


# ---------------------------------------------------------------- PPTX


def test_pptx_slides_and_notes(tree: Tree) -> None:
    make_pptx(tree.root / "deck.pptx")
    document = read_document(tree.roots, path="deck.pptx")

    assert document.kind == "pptx"
    assert [section.label for section in document.sections] == ["Slide 1", "Slide 2"]
    assert "Slide one" in document.sections[0].text
    assert "speaker note" not in document.sections[0].text
    assert document.sections[1].text == "[empty]"

    with_notes = read_document(tree.roots, path="deck.pptx", include_notes=True)
    assert "[Notes]" in with_notes.sections[0].text
    assert "speaker note" in with_notes.sections[0].text


def test_pptx_section_range(tree: Tree) -> None:
    make_pptx(tree.root / "deck.pptx")
    document = read_document(tree.roots, path="deck.pptx", sections="2")
    assert [section.index for section in document.sections] == [2]


# ---------------------------------------------------------------- XLSX


def test_xlsx_sheet_listing(tree: Tree) -> None:
    make_xlsx(tree.root / "book.xlsx")
    document = read_document(tree.roots, path="book.xlsx")

    assert document.kind == "xlsx"
    assert [section.text for section in document.sections] == ["", "", "", ""]
    labels = [section.label for section in document.sections]
    assert labels[0].startswith("Sheet: Data")
    assert "(hidden)" in labels[1]
    assert labels[2].startswith("Sheet: Wide")
    assert "60 cols" in labels[2]


def test_xlsx_sheet_rows(tree: Tree) -> None:
    make_xlsx(tree.root / "book.xlsx")
    document = read_document(tree.roots, path="book.xlsx", sheet="Data")

    assert len(document.sections) == 1
    section = document.sections[0]
    assert section.text.splitlines()[0] == "name\tqty"
    assert section.text.splitlines()[1] == "apple\t3"
    assert section.label.endswith("rows 1-3")


def test_xlsx_row_range(tree: Tree) -> None:
    make_xlsx(tree.root / "book.xlsx")
    document = read_document(tree.roots, path="book.xlsx", sheet="Data", rows="2-2")
    assert document.sections[0].text == "apple\t3"
    assert "rows 2-2" in document.sections[0].label


def test_xlsx_unknown_sheet(tree: Tree) -> None:
    make_xlsx(tree.root / "book.xlsx")
    with pytest.raises(ToolError, match="Sheet not found"):
        read_document(tree.roots, path="book.xlsx", sheet="Nope")


def test_xlsx_column_cap(tree: Tree) -> None:
    make_xlsx(tree.root / "book.xlsx")
    document = read_document(tree.roots, path="book.xlsx", sheet="Wide")
    assert len(document.sections[0].text.split("\t")) == 40


def test_xlsx_row_cap(tree: Tree) -> None:
    make_xlsx(tree.root / "book.xlsx")

    default = read_document(tree.roots, path="book.xlsx", sheet="Long")
    assert len(default.sections[0].text.splitlines()) == 100

    document = read_document(tree.roots, path="book.xlsx", sheet="Long", rows="1-500")
    assert len(document.sections[0].text.splitlines()) == 500
    assert "showing first 500" in document.sections[0].label


def test_xlsx_rows_beyond_sheet(tree: Tree) -> None:
    make_xlsx(tree.root / "book.xlsx")
    with pytest.raises(ToolError, match="beyond the document"):
        read_document(tree.roots, path="book.xlsx", sheet="Data", rows="50")


# ---------------------------------------------------------------- detection and errors


def test_renamed_docx_is_detected_by_magic(tree: Tree) -> None:
    target = tree.root / "renamed.pdf"
    make_docx(target)
    document = read_document(tree.roots, path="renamed.pdf")
    assert document.kind == "docx"


def test_ole_file_is_rejected(tree: Tree) -> None:
    (tree.root / "legacy.doc").write_bytes(OLE_MAGIC + b"\x00" * 64)
    with pytest.raises(ToolError, match="legacy or encrypted"):
        read_document(tree.roots, path="legacy.doc")


def test_broken_zip_is_rejected(tree: Tree) -> None:
    (tree.root / "broken.docx").write_bytes(b"PK\x03\x04garbage")
    with pytest.raises(ToolError, match="ZIP archive"):
        read_document(tree.roots, path="broken.docx")


def test_text_with_document_extension_is_rejected(tree: Tree) -> None:
    (tree.root / "fake.docx").write_text("just text\n")
    with pytest.raises(ToolError, match="Unsupported document type"):
        read_document(tree.roots, path="fake.docx")


def test_stat_path_reports_office_kinds(tree: Tree) -> None:
    make_docx(tree.root / "report.docx")
    make_xlsx(tree.root / "book.xlsx")

    assert stat_path(tree.roots, path="report.docx").subkind == "docx"
    assert stat_path(tree.roots, path="book.xlsx").subkind == "xlsx"


# ---------------------------------------------------------------- search


async def test_search_content_finds_office_text(tree: Tree) -> None:
    make_docx(tree.root / "report.docx", token="ZEBRA")
    make_pptx(tree.root / "deck.pptx", token="ZEBRA")
    make_xlsx(tree.root / "book.xlsx", token="ZEBRA")

    result = await search_content(tree.roots, pattern="ZEBRA", include_documents=True)
    found = {
        (Path(match.path).name, match.label) for match in result.matches if match.page is not None
    }
    assert ("report.docx", "Blocks 1-4 - Installation") in found
    assert ("deck.pptx", "Slide 1") in found
    assert ("book.xlsx", "Sheet: Data - 4 rows x 2 cols") in found
    assert result.documents_scanned == 3
    assert result.documents_skipped == 0


async def test_office_files_are_not_text_searched(tree: Tree) -> None:
    make_docx(tree.root / "report.docx", token="ZEBRA")
    result = await search_content(tree.roots, pattern="ZEBRA")
    assert result.matches == []


def test_section_parser_rows_wording() -> None:
    assert parse_section_spec("2-3", 10, what="rows") == [2, 3]
    with pytest.raises(DocumentError, match="rows"):
        parse_section_spec("20", 10, what="rows")
