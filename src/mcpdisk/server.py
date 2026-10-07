"""MCP server assembly.

Tools are thin wrappers: all logic lives in ``mcpdisk.tools`` so it can be
tested without an MCP client.
"""

from __future__ import annotations

from typing import Literal

from mcp.server import MCPServer

from . import __version__
from .config import Settings
from .entry import Entry
from .roots import Roots
from .tools.list_directory import DirectoryListing
from .tools.list_directory import list_directory as run_list_directory
from .tools.read_file import DEFAULT_MAX_BYTES, ReadResult
from .tools.read_file import read_file as run_read_file
from .tools.search_files import SearchResult
from .tools.search_files import search_files as run_search_files
from .tools.stat_path import stat_path as run_stat_path

INSTRUCTIONS = """\
Read-only filesystem access. Every path must lie inside the configured roots;
paths outside them are rejected. Symlinks are reported but never followed.

Typical flow: search_files to find candidates, then stat_path to check what a
file is, then read_file or read_document to read it.
"""


def build_server(settings: Settings) -> MCPServer:
    roots = Roots(settings.root_paths)

    mcp: MCPServer = MCPServer(
        "mcpdisk",
        version=__version__,
        instructions=INSTRUCTIONS,
    )

    @mcp.tool(name="list_directory")
    def list_directory_tool(
        path: str = ".",
        depth: int = 1,
        include_hidden: bool = False,
        limit: int = 500,
    ) -> DirectoryListing:
        """List files and directories below a path.

        Args:
            path: Directory to list, absolute or relative to the first root.
            depth: Levels to descend, 1 = only this directory (max 3).
            include_hidden: Include dotfiles and dot-directories.
            limit: Maximum number of entries to return (max 2000).
        """
        return run_list_directory(
            roots,
            path=path,
            depth=depth,
            include_hidden=include_hidden,
            limit=limit,
        )

    @mcp.tool(name="search_files")
    def search_files_tool(
        pattern: str,
        path: str = ".",
        max_depth: int = 8,
        include_hidden: bool = False,
        ignore: list[str] | None = None,
        limit: int = 200,
        sort: Literal["name", "mtime_desc", "size_desc"] = "name",
    ) -> SearchResult:
        """Find files and directories by glob pattern.

        Patterns use gitignore semantics against the path relative to the
        search root: "*.py" matches at any depth, "/main.py" only at the top,
        "src/**/*.toml" below src. VCS metadata, caches, virtual environments
        and build directories are always pruned.

        Args:
            pattern: Glob pattern, for example "*.py" or "src/**/*.toml".
            path: Directory to search, absolute or relative to the first root.
            max_depth: Levels to descend, 0 = unlimited (hard cap 32).
            include_hidden: Include dotfiles; default ignored directories stay out.
            ignore: Extra gitignore-style patterns to prune.
            limit: Maximum number of matches (max 2000).
            sort: "name", "mtime_desc" or "size_desc".
        """
        return run_search_files(
            roots,
            pattern=pattern,
            path=path,
            max_depth=max_depth,
            include_hidden=include_hidden,
            ignore=ignore,
            limit=limit,
            sort=sort,
            timeout_s=settings.timeout_s,
        )

    @mcp.tool(name="read_file")
    def read_file_tool(
        path: str,
        start_line: int = 1,
        end_line: int | None = None,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> ReadResult:
        """Read a text file, optionally a line range.

        Lines are returned with their 1-based line numbers so follow-up reads
        can target a specific range. Binary files are rejected; use stat_path
        to check "readable" first. Very long lines are shortened, and when the
        byte limit cuts the file, total_lines is null.

        Args:
            path: File to read, absolute or relative to the first root.
            start_line: First line to include, 1-based.
            end_line: Last line to include, inclusive; omit to read to the end.
            max_bytes: Maximum bytes read from the start (default 2 MB).
        """
        return run_read_file(
            roots,
            path=path,
            start_line=start_line,
            end_line=end_line,
            max_bytes=max_bytes,
        )

    @mcp.tool(name="stat_path")
    def stat_path_tool(path: str) -> Entry:
        """Return metadata for one path: kind, size, mtime, mode, symlink target.

        Also classifies regular files as text, binary or empty, which tells you
        whether read_file can handle them.

        Args:
            path: File or directory, absolute or relative to the first root.
        """
        return run_stat_path(roots, path=path)

    return mcp
