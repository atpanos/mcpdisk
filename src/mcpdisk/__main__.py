"""Entry point: python -m mcpdisk"""

from __future__ import annotations

import sys

import uvicorn

from .config import ConfigError, Settings
from .http_app import build_http_app
from .server import build_server


def main() -> None:
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"mcpdisk: {exc}", file=sys.stderr)
        raise SystemExit(2) from None

    server = build_server(settings)

    if settings.transport == "stdio":
        server.run()
        return

    app = build_http_app(server, settings)
    uvicorn.run(
        app,
        host=settings.http_host,
        port=settings.http_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
