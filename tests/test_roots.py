from __future__ import annotations

import os
from pathlib import Path

import pytest

from mcpdisk.roots import PathOutsideRoots, Roots

from .conftest import Tree


def test_resolves_root_and_children(tree: Tree) -> None:
    assert tree.roots.resolve(".") == tree.root
    assert tree.roots.resolve(str(tree.root)) == tree.root
    assert tree.roots.resolve("sub") == tree.subdir
    assert tree.roots.resolve("sub/b.py") == tree.nested_file


def test_empty_and_whitespace_path_means_root(tree: Tree) -> None:
    assert tree.roots.resolve("") == tree.root
    assert tree.roots.resolve("   ") == tree.root


def test_parent_escape_is_rejected(tree: Tree) -> None:
    with pytest.raises(PathOutsideRoots):
        tree.roots.resolve("../outside")
    with pytest.raises(PathOutsideRoots):
        tree.roots.resolve(str(tree.root / ".." / "outside" / "secret.txt"))


def test_absolute_outside_is_rejected(tree: Tree) -> None:
    with pytest.raises(PathOutsideRoots):
        tree.roots.resolve(str(tree.outside_file))
    with pytest.raises(PathOutsideRoots):
        tree.roots.resolve_entry(str(tree.outside))


def test_symlink_to_outside_is_rejected_when_followed(tree: Tree) -> None:
    with pytest.raises(PathOutsideRoots):
        tree.roots.resolve(str(tree.outside_link))


def test_symlink_itself_can_be_inspected(tree: Tree) -> None:
    resolved = tree.roots.resolve_entry(str(tree.outside_link))
    assert resolved == tree.outside_link
    assert os.readlink(resolved) == str(tree.outside_file)


def test_symlinked_parent_directory_cannot_escape(tree: Tree) -> None:
    # link-sub -> root/sub, so this stays inside; but a link to outside must fail.
    assert tree.roots.resolve("link-sub") == tree.subdir
    os.symlink(tree.outside, tree.root / "escape-dir")
    with pytest.raises(PathOutsideRoots):
        tree.roots.resolve("escape-dir/secret.txt")


def test_sibling_with_common_prefix_is_not_inside(tree: Tree) -> None:
    roots = Roots((tree.root,))
    sibling = tree.root.with_name(tree.root.name + "2")
    assert sibling not in roots
    assert tree.root in roots
    assert tree.subdir in roots


def test_root_that_is_a_symlink_is_normalized(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)

    roots = Roots((link,))
    assert roots.paths == (real,)
    assert roots.resolve(".") == real


def test_duplicate_roots_are_collapsed(tmp_path: Path) -> None:
    roots = Roots((tmp_path, tmp_path / "."))
    assert roots.paths == (tmp_path,)


def test_display_lists_all_roots(tmp_path: Path) -> None:
    roots = Roots((tmp_path,))
    assert roots.display == str(tmp_path)


def test_nonexistent_path_inside_root_resolves(tree: Tree) -> None:
    # Resolution must work before existence checks; tools report missing files.
    assert tree.roots.resolve("does-not-exist.txt") == tree.root / "does-not-exist.txt"
