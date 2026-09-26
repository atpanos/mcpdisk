from __future__ import annotations

import os
from pathlib import Path

import pytest

from mcpdisk.roots import Roots


class Tree:
    def __init__(self, root: Path, outside: Path) -> None:
        self.root = root
        self.outside = outside
        self.roots = Roots((root,))

        self.text_file = root / "a.txt"
        self.binary_file = root / "bin.dat"
        self.empty_file = root / "empty.txt"
        self.hidden_file = root / ".hidden"
        self.subdir = root / "sub"
        self.nested_file = self.subdir / "b.py"
        self.outside_file = outside / "secret.txt"
        self.outside_link = root / "link-out.txt"
        self.dir_link = root / "link-sub"


@pytest.fixture
def tree(tmp_path: Path) -> Tree:
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()

    (root / "a.txt").write_text("hello\nworld\n")
    (root / "bin.dat").write_bytes(b"\x00\x01\x02binary")
    (root / "empty.txt").write_bytes(b"")
    (root / ".hidden").write_text("secret\n")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("[core]\n")
    (root / "sub").mkdir()
    (root / "sub" / "b.py").write_text("print('b')\n")
    (outside / "secret.txt").write_text("outside\n")

    os.symlink(outside / "secret.txt", root / "link-out.txt")
    os.symlink(root / "sub", root / "link-sub")

    return Tree(root, outside)


@pytest.fixture
def custom_roots() -> Roots:
    return Roots((Path("/tmp"),))
