from __future__ import annotations

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcpdisk.config import Settings
from mcpdisk.server import build_server
from mcpdisk.tools.list_directory import DirectoryListing

from .conftest import Tree


async def test_tools_are_registered(tree: Tree) -> None:
    server = build_server(Settings(root_paths=(tree.root,)))
    tools = {tool.name: tool for tool in await server.list_tools()}
    assert set(tools) == {
        "list_directory",
        "read_document",
        "read_file",
        "search_content",
        "search_files",
        "stat_path",
    }
    assert "metadata" in (tools["stat_path"].description or "")
    assert tools["list_directory"].input_schema["type"] == "object"
    assert "sort" in tools["search_files"].input_schema["properties"]
    assert "start_line" in tools["read_file"].input_schema["properties"]
    assert "is_regex" in tools["search_content"].input_schema["properties"]
    assert "sections" in tools["read_document"].input_schema["properties"]


async def test_search_content_over_mcp(tree: Tree) -> None:
    server = build_server(Settings(root_paths=(tree.root,)))
    result = await server.call_tool("search_content", {"pattern": "world"})
    assert result.structured_content is not None
    matches = result.structured_content["matches"]
    assert len(matches) == 1
    assert matches[0]["line"] == 2


async def test_search_content_uses_configured_result_limit(tree: Tree) -> None:
    server = build_server(Settings(root_paths=(tree.root,), max_results=1))
    result = await server.call_tool("search_content", {"pattern": "l"})
    assert result.structured_content is not None
    assert len(result.structured_content["matches"]) == 1
    assert result.structured_content["stop_reason"] == "max_results"


async def test_search_content_override_cannot_exceed_configured_limit(tree: Tree) -> None:
    server = build_server(Settings(root_paths=(tree.root,), max_results=1))
    result = await server.call_tool("search_content", {"pattern": "l", "max_results": 500})
    assert result.structured_content is not None
    assert len(result.structured_content["matches"]) == 1


async def test_search_content_default_finds_all_matches(tree: Tree) -> None:
    server = build_server(Settings(root_paths=(tree.root,)))
    result = await server.call_tool("search_content", {"pattern": "l"})
    assert result.structured_content is not None
    assert len(result.structured_content["matches"]) == 2


async def test_call_tool_returns_structured_content(tree: Tree) -> None:
    server = build_server(Settings(root_paths=(tree.root,)))
    result = await server.call_tool("list_directory", {"path": ".", "limit": 10})
    assert result.structured_content is not None
    listing = DirectoryListing.model_validate(result.structured_content)
    assert listing.returned == len(listing.entries)
    assert any(entry.name == "a.txt" for entry in listing.entries)


async def test_tool_failure_is_reported_as_error(tree: Tree) -> None:
    server = build_server(Settings(root_paths=(tree.root,)))
    with pytest.raises(ToolError, match="outside the allowed roots"):
        await server.call_tool("stat_path", {"path": str(tree.outside_file)})
