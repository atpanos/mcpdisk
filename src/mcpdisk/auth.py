"""Bearer-token authentication as pure ASGI middleware.

Pure ASGI (not BaseHTTPMiddleware) so streaming responses are not wrapped or
buffered. ``/healthz`` stays open for container health checks.
"""

from __future__ import annotations

import secrets
from typing import Any

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

OPEN_PATHS = frozenset({"/healthz"})


def token_ok(header: str | None, expected: str) -> bool:
    """Check ``Authorization: Bearer <token>`` using a constant-time compare."""
    if not header:
        return False
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer":
        return False
    return secrets.compare_digest(value.strip(), expected)


class BearerAuthMiddleware:
    """Reject unauthorized HTTP requests before they reach the MCP handler."""

    def __init__(self, app: ASGIApp, *, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") in OPEN_PATHS:
            await self.app(scope, receive, send)
            return

        headers: Any = Headers(scope=scope)
        if not token_ok(headers.get("authorization"), self.token):
            response = JSONResponse(
                {"error": "unauthorized"},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="mcpdisk"'},
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)
