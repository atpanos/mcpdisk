from __future__ import annotations

from pathlib import Path

from mcpdisk.ignore import IgnoreRules
from mcpdisk.walk import WalkOptions, WalkState, walk

from .conftest import Tree


def collect(tree: Tree, **options) -> tuple[list[str], WalkState]:
    state = WalkState()
    opts = WalkOptions(**options)
    paths = [
        path.relative_to(tree.root).as_posix()
        for path in walk(tree.root, IgnoreRules(), opts, state)
    ]
    return paths, state


def test_walk_visits_nested_directories(tree: Tree) -> None:
    paths, state = collect(tree)
    assert "a.txt" in paths
    assert "sub/b.py" in paths
    assert "sub/deep/c.py" in paths
    assert state.stop_reason is None
    assert state.scanned > 0


def test_walk_prunes_default_ignores(tree: Tree) -> None:
    paths, _ = collect(tree)
    assert not any(path.startswith(("node_modules/", "build/", ".git/")) for path in paths)
    assert "node_modules" not in paths
    assert "build" not in paths


def test_walk_skips_hidden_by_default(tree: Tree) -> None:
    paths, _ = collect(tree)
    assert ".hidden" not in paths
    assert ".git" not in paths


def test_walk_can_include_hidden_but_not_default_ignores(tree: Tree) -> None:
    paths, _ = collect(tree, include_hidden=True)
    assert ".hidden" in paths
    assert ".git" not in paths
    assert not any(path.startswith(".git/") for path in paths)


def test_walk_depth_limit(tree: Tree) -> None:
    shallow, _ = collect(tree, max_depth=1)
    assert "main.py" in shallow
    assert "sub" in shallow
    assert "sub/b.py" not in shallow

    two, _ = collect(tree, max_depth=2)
    assert "sub/b.py" in two
    assert "sub/deep/c.py" not in two


def test_walk_zero_depth_means_unlimited(tree: Tree) -> None:
    paths, _ = collect(tree, max_depth=0)
    assert "sub/deep/c.py" in paths


def test_walk_never_descends_into_symlinked_directories(tree: Tree) -> None:
    paths, _ = collect(tree)
    assert "escape-dir" in paths
    assert not any(path.startswith("escape-dir/") for path in paths)
    assert "link-sub" in paths
    assert not any(path.startswith("link-sub/") for path in paths)


def test_walk_stops_at_max_entries(tree: Tree) -> None:
    paths, state = collect(tree, max_entries=3)
    # The first entries are pruned (.git, build, node_modules), so no matches
    # may be yielded yet; the important part is the controlled stop.
    assert len(paths) <= 3
    assert state.scanned == 3
    assert state.stop_reason == "max_entries"


def test_walk_stops_on_timeout(tree: Tree) -> None:
    paths, state = collect(tree, timeout_s=-1)
    assert paths == []
    assert state.stop_reason == "timeout"


def test_walk_counts_unreadable_directories(tree: Tree, monkeypatch) -> None:
    import os

    if os.geteuid() == 0:
        import pytest

        pytest.skip("permission checks do not apply to root")

    locked = tree.root / "sub" / "deep"
    locked.chmod(0o000)
    try:
        paths, state = collect(tree, max_depth=3)
    finally:
        locked.chmod(0o755)

    assert state.skipped == 1
    assert "sub/b.py" in paths
    assert "sub/deep/c.py" not in paths


def test_walk_relative_paths_only(tree: Tree) -> None:
    paths, _ = collect(tree)
    assert all(not Path(path).is_absolute() for path in paths)
