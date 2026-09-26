"""MCP server assembly.

Tools are thin wrappers: all logic lives in ``mcpdisk.tools`` so it can be
tested without an MCP client.
"""

from __future__ import annotations

from mcp.server import MCPServer

from . import __version__
from .config import Settings
from .entry import Entry
from .roots import Roots
from .tools.list_directory import DirectoryListing
from .tools.list_directory import list_directory as run_list_directory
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
