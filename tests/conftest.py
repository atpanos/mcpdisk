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
        self.root_main = root / "main.py"
        self.subdir = root / "sub"
        self.sub_main = self.subdir / "main.py"
        self.nested_file = self.subdir / "b.py"
        self.deep_file = self.subdir / "deep" / "c.py"
        self.outside_file = outside / "secret.txt"
        self.outside_link = root / "link-out.txt"
        self.dir_link = root / "link-sub"
        self.escape_dir = root / "escape-dir"
        self.min_js_root = root / "app.min.js"
        self.min_js_sub = self.subdir / "app.min.js"
        self.node_modules_file = root / "node_modules" / "pkg" / "index.js"
        self.build_file = root / "build" / "out.txt"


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
    (root / "main.py").write_text("root main\n")
    (root / "app.min.js").write_text("minified\n")

    (root / "sub").mkdir()
    (root / "sub" / "b.py").write_text("print('b')\n")
    (root / "sub" / "main.py").write_text("sub main\n")
    (root / "sub" / "app.min.js").write_text("minified\n")
    (root / "sub" / "deep").mkdir()
    (root / "sub" / "deep" / "c.py").write_text("deep\n")

    (root / "node_modules" / "pkg").mkdir(parents=True)
    (root / "node_modules" / "pkg" / "index.js").write_text("ignored\n")
    (root / "build").mkdir()
    (root / "build" / "out.txt").write_text("ignored\n")

    (outside / "secret.txt").write_text("outside\n")
    (outside / "leak.py").write_text("leak\n")

    os.symlink(outside / "secret.txt", root / "link-out.txt")
    os.symlink(root / "sub", root / "link-sub")
    os.symlink(outside, root / "escape-dir")

    return Tree(root, outside)


@pytest.fixture
def custom_roots() -> Roots:
    return Roots((Path("/tmp"),))
