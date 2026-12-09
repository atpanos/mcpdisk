"""MCP server assembly.

Tools are thin wrappers: all logic lives in ``mcpdisk.tools`` so it can be
tested without an MCP client.
"""

from __future__ import annotations

from typing import Literal

from mcp.server import MCPServer

from . import __version__
from .cache import ExtractionCache
from .config import Settings
from .entry import Entry
from .roots import Roots
from .tools.list_directory import DirectoryListing
from .tools.list_directory import list_directory as run_list_directory
from .tools.read_document import DEFAULT_MAX_CHARS, Document
from .tools.read_document import read_document as run_read_document
from .tools.read_file import DEFAULT_MAX_BYTES, ReadResult
from .tools.read_file import read_file as run_read_file
from .tools.search_content import ContentResult
from .tools.search_content import search_content as run_search_content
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
    extraction_cache = ExtractionCache(settings.cache_entries)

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

    @mcp.tool(name="search_content")
    async def search_content_tool(
        pattern: str,
        path: str = ".",
        is_regex: bool = False,
        case_sensitive: bool = False,
        file_glob: str | None = None,
        context_lines: int = 0,
        max_results: int = settings.max_results,
        max_depth: int = 16,
        include_hidden: bool = False,
        ignore: list[str] | None = None,
        max_file_bytes: int | None = None,
        include_documents: bool = False,
    ) -> ContentResult:
        """Search text file contents line by line.

        Literal by default; set is_regex for a regular expression (per-line
        timeout protects against catastrophic backtracking). Binary files and
        files above the byte limit are skipped and counted. Use file_glob to
        restrict which files are read.

        With include_documents, PDFs are searched page by page and matches carry
        a page number instead of a line in the file.

        Args:
            pattern: Text or regular expression to find.
            path: Directory to search, absolute or relative to the first root.
            is_regex: Treat pattern as a regular expression.
            case_sensitive: Match case exactly; default is insensitive.
            file_glob: Only search files matching this gitignore-style glob.
            context_lines: Lines of context before/after each match (0-5).
            max_results: Maximum matches to return; defaults to and is capped
                by the server's MCP_MAX_RESULTS setting.
            max_depth: Levels to descend, 0 = unlimited.
            include_hidden: Include dotfiles.
            ignore: Extra gitignore-style patterns to prune.
            max_file_bytes: Skip larger files; capped by server configuration.
            include_documents: Also search text layers of PDFs (max 50 files).
        """
        limit = max_file_bytes if max_file_bytes is not None else settings.max_file_bytes
        return await run_search_content(
            roots,
            pattern=pattern,
            path=path,
            is_regex=is_regex,
            case_sensitive=case_sensitive,
            file_glob=file_glob,
            context_lines=context_lines,
            max_results=min(max_results, settings.max_results),
            max_depth=max_depth,
            include_hidden=include_hidden,
            ignore=ignore,
            max_file_bytes=min(limit, settings.max_file_bytes),
            include_documents=include_documents,
            cache=extraction_cache,
            timeout_s=settings.timeout_s,
        )

    @mcp.tool(name="read_document")
    def read_document_tool(
        path: str,
        sections: str | None = None,
        sheet: str | None = None,
        rows: str | None = None,
        include_notes: bool = False,
        include_outputs: bool = False,
        entry: str | None = None,
        table: str | None = None,
        max_chars: int = DEFAULT_MAX_CHARS,
    ) -> Document:
        """Read a document section by section.

        PDFs are read page by page ("S. 1"), DOCX in blocks of 40 paragraphs
        and tables, PPTX per slide, XLSX per sheet, notebooks per cell, mail per
        body part, subtitles in blocks of 100 cues, HTML in line chunks, SQLite
        per table, and archives per entry. Scanned PDFs without a text layer
        are reported instead of returning garbage; OCR is not supported.

        Args:
            path: Document file, absolute or relative to the first root.
            sections: Range like "3", "2-5" or "5-" for pages, slides, blocks,
                cells, mail parts, subtitle blocks or HTML chunks.
            sheet: Sheet name for XLSX; omit to list sheets without content.
            rows: Row range for XLSX like "1-100" (max 500 rows per sheet).
            include_notes: Include speaker notes for PPTX.
            include_outputs: Include cell outputs for IPYNB.
            entry: Archive entry name for ZIP/TAR; omit to list entries.
            table: Table name for SQLite; omit to show the schema.
            max_chars: Character budget for this call (max 100000).
        """
        return run_read_document(
            roots,
            path=path,
            sections=sections,
            sheet=sheet,
            rows=rows,
            include_notes=include_notes,
            include_outputs=include_outputs,
            entry=entry,
            table=table,
            max_chars=min(max_chars, settings.max_doc_chars),
            cache=extraction_cache,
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
