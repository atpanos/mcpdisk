"""HTTP app: Streamable HTTP endpoint, health check and DNS-rebinding guard."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from .auth import BearerAuthMiddleware
from .config import Settings

MCP_PATH = "/mcp"
HEALTH_PATH = "/healthz"


def allowed_hosts(settings: Settings) -> list[str]:
    port = settings.http_port
    hosts = [
        f"127.0.0.1:{port}",
        f"localhost:{port}",
        f"[::1]:{port}",
        f"{settings.http_host}:{port}",
    ]
    if settings.public_url:
        netloc = urlsplit(settings.public_url).netloc
        if netloc:
            hosts.append(netloc)
    return list(dict.fromkeys(hosts))


def allowed_origins(settings: Settings) -> list[str]:
    port = settings.http_port
    origins = [
        f"http://127.0.0.1:{port}",
        f"http://localhost:{port}",
        f"http://[::1]:{port}",
    ]
    if settings.public_url:
        parts = urlsplit(settings.public_url)
        if parts.scheme and parts.netloc:
            origins.append(f"{parts.scheme}://{parts.netloc}")
    return list(dict.fromkeys(origins))


async def healthz(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


def build_http_app(server: MCPServer, settings: Settings) -> Starlette:
    """Build the ASGI app.

    The MCP app is mounted at "/" so its own "/mcp" route stays intact.
    Mounting skips the sub-app lifespan, hence the explicit session manager
    lifespan here. Responses are JSON-only: there are no server-initiated
    notifications that would need a stream.
    """
    mcp_app = server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts(settings),
            allowed_origins=allowed_origins(settings),
        ),
    )

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        async with server.session_manager.run():
            yield

    middleware = []
    if settings.auth_token:
        middleware.append(Middleware(BearerAuthMiddleware, token=settings.auth_token))

    return Starlette(
        routes=[
            Route(HEALTH_PATH, healthz),
            Mount("/", app=mcp_app),
        ],
        middleware=middleware,
        lifespan=lifespan,
    )
