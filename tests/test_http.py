from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
import pytest

from mcpdisk.auth import token_ok
from mcpdisk.config import ConfigError, Settings
from mcpdisk.http_app import allowed_hosts, build_http_app
from mcpdisk.server import build_server

from .conftest import Tree

TOKEN = "test-token"
BASE = "http://127.0.0.1:8000"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "1.0"},
    },
}


def make_app(tree: Tree):
    settings = Settings(
        root_paths=(tree.root,),
        transport="http",
        http_host="127.0.0.1",
        http_port=8000,
        auth_token=TOKEN,
    )
    return build_http_app(build_server(settings), settings)


@asynccontextmanager
async def http_client(app) -> AsyncIterator[httpx2.AsyncClient]:
    async with app.router.lifespan_context(app):
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url=BASE) as client:
            yield client


def test_token_ok() -> None:
    assert token_ok("Bearer secret", "secret") is True
    assert token_ok("bearer secret", "secret") is True
    assert token_ok("Bearer wrong", "secret") is False
    assert token_ok("Basic secret", "secret") is False
    assert token_ok(None, "secret") is False
    assert token_ok("", "secret") is False


def test_http_settings_require_token_off_loopback() -> None:
    with pytest.raises(ConfigError, match="MCP_AUTH_TOKEN is required"):
        Settings.from_env(
            {
                "MCP_TRANSPORT": "http",
                "MCP_HTTP_HOST": "0.0.0.0",
                "MCPDISK_ROOTS": "/tmp",
            }
        )

    settings = Settings.from_env(
        {
            "MCP_TRANSPORT": "http",
            "MCP_HTTP_HOST": "0.0.0.0",
            "MCP_AUTH_TOKEN": "secret",
            "MCPDISK_ROOTS": "/tmp",
        }
    )
    assert settings.auth_token == "secret"


def test_allowed_hosts_include_public_url() -> None:
    settings = Settings(
        root_paths=(),
        http_host="0.0.0.0",
        http_port=9000,
        public_url="https://mcp.example.com",
    )
    hosts = allowed_hosts(settings)
    assert "127.0.0.1:9000" in hosts
    assert "localhost:9000" in hosts
    assert "mcp.example.com" in hosts


async def test_healthz_is_open(tree: Tree) -> None:
    app = make_app(tree)
    async with http_client(app) as client:
        response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_mcp_requires_token(tree: Tree) -> None:
    app = make_app(tree)
    async with http_client(app) as client:
        missing = await client.post("/mcp", json=INITIALIZE)
        wrong = await client.post("/mcp", json=INITIALIZE, headers={"Authorization": "Bearer nope"})
    assert missing.status_code == 401
    assert missing.headers["www-authenticate"].startswith("Bearer")
    assert wrong.status_code == 401


async def test_initialize_over_http(tree: Tree) -> None:
    app = make_app(tree)
    async with http_client(app) as client:
        response = await client.post("/mcp", json=INITIALIZE, headers=AUTH)
    assert response.status_code == 200
    payload = response.json()
    assert payload["result"]["serverInfo"]["name"] == "mcpdisk"
    assert "tools" in payload["result"]["capabilities"]


async def test_tool_call_over_http(tree: Tree) -> None:
    app = make_app(tree)
    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "stat_path", "arguments": {"path": "a.txt"}},
    }
    async with http_client(app) as client:
        response = await client.post("/mcp", json=call, headers=AUTH)
    assert response.status_code == 200
    result = response.json()["result"]
    assert result["structuredContent"]["kind"] == "file"
    assert result["isError"] is False


async def test_invalid_host_is_rejected(tree: Tree) -> None:
    app = make_app(tree)
    async with http_client(app) as client:
        response = await client.post(
            "/mcp",
            json=INITIALIZE,
            headers={**AUTH, "Host": "evil.example"},
        )
    assert response.status_code == 421


async def test_without_token_no_auth_middleware(tree: Tree) -> None:
    settings = Settings(
        root_paths=(tree.root,),
        transport="http",
        http_host="127.0.0.1",
        http_port=8000,
    )
    app = build_http_app(build_server(settings), settings)

    async with http_client(app) as client:
        response = await client.post("/mcp", json=INITIALIZE)
    assert response.status_code == 200
