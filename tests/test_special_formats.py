from __future__ import annotations

import io
import json
import sqlite3
import tarfile
import zipfile
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcpdisk.tools.read_document import read_document
from mcpdisk.tools.stat_path import stat_path

from .conftest import Tree

# ---------------------------------------------------------------- fixtures


def make_ipynb(path: Path) -> None:
    payload = {
        "cells": [
            {
                "cell_type": "markdown",
                "source": ["# Notebook title\n", "Some text"],
                "metadata": {},
            },
            {
                "cell_type": "code",
                "source": ["print('hello')"],
                "outputs": [
                    {"output_type": "stream", "name": "stdout", "text": ["hello\n"]},
                    {
                        "output_type": "execute_result",
                        "data": {"text/plain": ["42"]},
                        "metadata": {},
                    },
                ],
                "metadata": {},
            },
        ],
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    path.write_text(json.dumps(payload))


def make_eml(path: Path, *, html_only: bool = False, attachment: bool = False) -> None:
    if html_only:
        body = (
            "MIME-Version: 1.0\r\n"
            "Content-Type: text/html; charset=utf-8\r\n"
            "\r\n"
            "<html><body><p>HTML <b>body</b> text</p></body></html>\r\n"
        )
    else:
        body = (
            "MIME-Version: 1.0\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            "\r\n"
            "Plain body text\r\n"
        )
    headers = (
        "From: Alice <alice@example.com>\r\n"
        "To: Bob <bob@example.com>\r\n"
        "Date: Thu, 1 Jan 2026 10:00:00 +0000\r\n"
        "Subject: Test subject\r\n"
    )
    if not attachment:
        path.write_bytes((headers + body).encode())
        return

    boundary = "BOUNDARY"
    message = (
        headers
        + "MIME-Version: 1.0\r\n"
        + f"Content-Type: multipart/mixed; boundary={boundary}\r\n"
        + "\r\n"
        + f"--{boundary}\r\n"
        + "Content-Type: text/plain; charset=utf-8\r\n\r\n"
        + "Body with attachment\r\n"
        + f"--{boundary}\r\n"
        + "Content-Type: application/octet-stream\r\n"
        + 'Content-Disposition: attachment; filename="data.bin"\r\n'
        + "Content-Transfer-Encoding: base64\r\n\r\n"
        + "AAECAw==\r\n"
        + f"--{boundary}--\r\n"
    )
    path.write_bytes(message.encode())


def make_srt(path: Path, *, cues: int = 2) -> None:
    blocks = []
    for number in range(1, cues + 1):
        start = f"00:00:{number - 1:02d},000"
        end = f"00:00:{number:02d},000"
        blocks.append(f"{number}\n{start} --> {end}\nLine {number}")
    path.write_text("\n\n".join(blocks) + "\n")


def make_vtt(path: Path) -> None:
    path.write_text(
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:02.000\nHello VTT\n\n"
        "00:00:03.000 --> 00:00:04.000\nSecond cue\n"
    )


def make_html(path: Path) -> None:
    path.write_text(
        "<html><head><style>.x{}</style><script>alert('bad')</script></head>"
        "<body><nav>menu</nav><h1>Title</h1><p>Body text</p>"
        "<footer>foot</footer></body></html>"
    )


def make_sqlite(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        connection.executemany(
            "INSERT INTO items (name) VALUES (?)",
            [(f"item {number}",) for number in range(150)],
        )
        connection.execute("CREATE TABLE meta (key TEXT, value TEXT)")
        connection.execute("INSERT INTO meta VALUES ('version', '1')")
        connection.commit()
    finally:
        connection.close()


def make_zip(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("notes.txt", "zip entry text")
        archive.writestr("data.bin", b"\x00\x01\x02")
        archive.writestr("../evil.txt", "nope")


def make_tar(path: Path) -> None:
    with tarfile.open(path, "w") as archive:
        data = b"tar entry text"
        info = tarfile.TarInfo("inside.txt")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))


# ---------------------------------------------------------------- notebook


def test_ipynb_cells(tree: Tree) -> None:
    make_ipynb(tree.root / "book.ipynb")
    document = read_document(tree.roots, path="book.ipynb")

    assert document.kind == "ipynb"
    assert [section.label for section in document.sections] == [
        "Cell 1 (markdown)",
        "Cell 2 (code)",
    ]
    assert "Notebook title" in document.sections[0].text
    assert "[Output]" not in document.sections[1].text

    with_outputs = read_document(tree.roots, path="book.ipynb", include_outputs=True)
    assert "[Output]" in with_outputs.sections[1].text
    assert "42" in with_outputs.sections[1].text


def test_ipynb_invalid(tree: Tree) -> None:
    (tree.root / "broken.ipynb").write_text("{not json")
    with pytest.raises(ToolError, match="not a valid notebook"):
        read_document(tree.roots, path="broken.ipynb")


# ---------------------------------------------------------------- mail


def test_eml_plain(tree: Tree) -> None:
    make_eml(tree.root / "mail.eml")
    document = read_document(tree.roots, path="mail.eml")

    assert document.kind == "eml"
    assert document.sections[0].label == "Headers"
    assert "Subject: Test subject" in document.sections[0].text
    assert document.sections[1].label == "Body (text/plain)"
    assert "Plain body text" in document.sections[1].text


def test_eml_html_only(tree: Tree) -> None:
    make_eml(tree.root / "mail.eml", html_only=True)
    document = read_document(tree.roots, path="mail.eml")
    assert "HTML body text" in document.sections[1].text


def test_eml_attachment_is_listed_only(tree: Tree) -> None:
    make_eml(tree.root / "mail.eml", attachment=True)
    document = read_document(tree.roots, path="mail.eml")
    assert document.sections[-1].label == "Attachments"
    assert "data.bin" in document.sections[-1].text


# ---------------------------------------------------------------- subtitles


def test_srt_blocks(tree: Tree) -> None:
    make_srt(tree.root / "movie.srt", cues=2)
    document = read_document(tree.roots, path="movie.srt")

    assert document.kind == "srt"
    assert document.sections[0].label == "00:00:00,000"
    assert "Line 1" in document.sections[0].text
    assert "Line 2" in document.sections[0].text


def test_srt_section_chunks(tree: Tree) -> None:
    make_srt(tree.root / "movie.srt", cues=150)
    document = read_document(tree.roots, path="movie.srt")
    assert len(document.sections) == 2

    second = read_document(tree.roots, path="movie.srt", sections="2")
    assert second.sections[0].index == 2
    assert "Line 150" in second.sections[0].text


def test_vtt_header_is_skipped(tree: Tree) -> None:
    make_vtt(tree.root / "movie.vtt")
    document = read_document(tree.roots, path="movie.vtt")
    assert document.kind == "vtt"
    assert document.sections[0].label == "00:00:01.000"
    assert "Hello VTT" in document.sections[0].text


# ---------------------------------------------------------------- html


def test_html_text_extraction(tree: Tree) -> None:
    make_html(tree.root / "page.html")
    document = read_document(tree.roots, path="page.html")

    assert document.kind == "html"
    text = document.sections[0].text
    assert "Title" in text
    assert "Body text" in text
    assert "alert" not in text
    assert "menu" not in text
    assert "foot" not in text


# ---------------------------------------------------------------- sqlite


def test_sqlite_schema(tree: Tree) -> None:
    make_sqlite(tree.root / "store.db")
    document = read_document(tree.roots, path="store.db")

    assert document.kind == "sqlite"
    assert document.sections[0].label == "Schema"
    text = document.sections[0].text
    assert "items (150 rows)" in text
    assert "meta (1 rows)" in text


def test_sqlite_table_rows(tree: Tree) -> None:
    make_sqlite(tree.root / "store.db")
    document = read_document(tree.roots, path="store.db", table="items")

    assert document.sections[0].label == "Table: items - 100 rows"
    lines = document.sections[0].text.splitlines()
    assert lines[0] == "id\tname"
    assert len(lines) == 101
    assert lines[1] == "1\titem 0"


def test_sqlite_unknown_table(tree: Tree) -> None:
    make_sqlite(tree.root / "store.db")
    with pytest.raises(ToolError, match="table not found"):
        read_document(tree.roots, path="store.db", table="nope")


def test_sqlite_invalid_file(tree: Tree) -> None:
    (tree.root / "broken.db").write_bytes(b"not a database")
    with pytest.raises(ToolError, match="not a valid SQLite database"):
        read_document(tree.roots, path="broken.db")


# ---------------------------------------------------------------- zip


def test_zip_listing(tree: Tree) -> None:
    make_zip(tree.root / "bundle.zip")
    document = read_document(tree.roots, path="bundle.zip")

    assert document.kind == "zip"
    assert document.sections[0].label == "Archive (3 entries)"
    text = document.sections[0].text
    assert "notes.txt" in text
    assert "unsafe name" in text


def test_zip_entry_text(tree: Tree) -> None:
    make_zip(tree.root / "bundle.zip")
    document = read_document(tree.roots, path="bundle.zip", entry="notes.txt")
    assert document.sections[0].label == "Entry: notes.txt"
    assert document.sections[0].text == "zip entry text"


def test_zip_binary_entry(tree: Tree) -> None:
    make_zip(tree.root / "bundle.zip")
    document = read_document(tree.roots, path="bundle.zip", entry="data.bin")
    assert "binary" in document.sections[0].label
    assert "not decoded" in document.sections[0].text


def test_zip_slip_is_rejected(tree: Tree) -> None:
    make_zip(tree.root / "bundle.zip")
    with pytest.raises(ToolError, match="unsafe entry name"):
        read_document(tree.roots, path="bundle.zip", entry="../evil.txt")


def test_zip_bomb_ratio_is_rejected(tree: Tree) -> None:
    target = tree.root / "bomb.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("zeros.txt", b"\x00" * 5_000_000)

    with pytest.raises(ToolError, match="compression ratio"):
        read_document(tree.roots, path="bomb.zip", entry="zeros.txt")


def test_zip_listing_truncates(tree: Tree) -> None:
    target = tree.root / "many.zip"
    with zipfile.ZipFile(target, "w") as archive:
        for number in range(250):
            archive.writestr(f"file-{number}.txt", "x")

    document = read_document(tree.roots, path="many.zip")
    lines = document.sections[0].text.splitlines()
    assert len(lines) == 201
    assert lines[0].startswith("file\t")
    assert "50 more entries" in lines[-1]
    assert document.note == "listing truncated"
    assert document.truncated is True


# ---------------------------------------------------------------- tar


def test_tar_listing_and_entry(tree: Tree) -> None:
    make_tar(tree.root / "bundle.tar")
    listing = read_document(tree.roots, path="bundle.tar")
    assert listing.kind == "tar"
    assert "inside.txt" in listing.sections[0].text

    entry = read_document(tree.roots, path="bundle.tar", entry="inside.txt")
    assert entry.sections[0].text == "tar entry text"


def test_tar_unsafe_name_is_rejected(tree: Tree) -> None:
    target = tree.root / "evil.tar"
    with tarfile.open(target, "w") as archive:
        data = b"nope"
        info = tarfile.TarInfo("../evil.txt")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))

    with pytest.raises(ToolError, match="unsafe entry name"):
        read_document(tree.roots, path="evil.tar", entry="../evil.txt")


def test_gzip_is_rejected(tree: Tree) -> None:
    import gzip

    (tree.root / "single.gz").write_bytes(gzip.compress(b"hello"))
    with pytest.raises(ToolError, match="gzip file"):
        read_document(tree.roots, path="single.gz")


# ---------------------------------------------------------------- detection


def test_stat_path_reports_special_kinds(tree: Tree) -> None:
    make_ipynb(tree.root / "book.ipynb")
    make_html(tree.root / "page.html")
    make_sqlite(tree.root / "store.db")
    make_zip(tree.root / "bundle.zip")
    make_tar(tree.root / "bundle.tar")
    make_eml(tree.root / "mail.eml")

    assert stat_path(tree.roots, path="book.ipynb").subkind == "ipynb"
    assert stat_path(tree.roots, path="book.ipynb").content == "text"
    assert stat_path(tree.roots, path="book.ipynb").readable is True

    assert stat_path(tree.roots, path="page.html").subkind == "html"
    assert stat_path(tree.roots, path="page.html").readable is True

    assert stat_path(tree.roots, path="store.db").subkind == "sqlite"
    assert stat_path(tree.roots, path="store.db").readable is False

    assert stat_path(tree.roots, path="bundle.zip").subkind == "zip"
    assert stat_path(tree.roots, path="bundle.tar").subkind == "tar"
    assert stat_path(tree.roots, path="mail.eml").subkind == "eml"


def test_renamed_sqlite_is_detected(tree: Tree) -> None:
    make_sqlite(tree.root / "renamed.bin")
    document = read_document(tree.roots, path="renamed.bin")
    assert document.kind == "sqlite"


def test_read_document_sections_selection_for_notebook(tree: Tree) -> None:
    make_ipynb(tree.root / "book.ipynb")
    document = read_document(tree.roots, path="book.ipynb", sections="2")
    assert [section.index for section in document.sections] == [2]
