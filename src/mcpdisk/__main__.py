"""Entry point: python -m mcpdisk"""

from __future__ import annotations

import sys

from .config import ConfigError, Settings
from .server import build_server


def main() -> None:
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"mcpdisk: {exc}", file=sys.stderr)
        raise SystemExit(2) from None

    if settings.transport == "http":
        print(
            "mcpdisk: MCP_TRANSPORT=http is not implemented yet (step 08). "
            "Use MCP_TRANSPORT=stdio or unset it.",
            file=sys.stderr,
        )
        raise SystemExit(2)

    build_server(settings).run()


if __name__ == "__main__":
    main()
