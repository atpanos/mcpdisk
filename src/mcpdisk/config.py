"""Configuration from environment variables.

Every limit lives here; tool code never hard-codes one.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

DEFAULT_MAX_RESULTS = 200
DEFAULT_MAX_FILE_BYTES = 10 * 1024 * 1024
DEFAULT_MAX_DOC_CHARS = 20_000
DEFAULT_TIMEOUT_S = 15.0
DEFAULT_CACHE_ENTRIES = 32
DEFAULT_HTTP_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 8000

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


class ConfigError(RuntimeError):
    """Invalid or unusable configuration. Aborts the server at startup."""


def _env_int(
    env: Mapping[str, str],
    name: str,
    default: int,
    *,
    minimum: int,
    maximum: int,
) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from None
    if not minimum <= value <= maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}, got {value}")
    return value


def _env_float(
    env: Mapping[str, str],
    name: str,
    default: float,
    *,
    minimum: float,
    maximum: float,
) -> float:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from None
    if not minimum <= value <= maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}, got {value}")
    return value


def _parse_roots(env: Mapping[str, str]) -> tuple[Path, ...]:
    raw = env.get("MCPDISK_ROOTS", "").strip()
    if not raw:
        return (Path(os.path.realpath(Path.cwd())),)

    roots: list[Path] = []
    for part in raw.split(os.pathsep):
        part = part.strip()
        if not part:
            continue
        candidate = Path(part).expanduser()
        if not candidate.is_absolute():
            candidate = Path.cwd() / candidate
        real = Path(os.path.realpath(candidate))
        if not real.exists():
            raise ConfigError(f"MCPDISK_ROOTS entry does not exist: {part}")
        if not real.is_dir():
            raise ConfigError(f"MCPDISK_ROOTS entry is not a directory: {part}")
        roots.append(real)

    if not roots:
        raise ConfigError("MCPDISK_ROOTS contains no usable paths")
    # Keep the first occurrence of each root, stable order.
    return tuple(dict.fromkeys(roots))


def _parse_transport(env: Mapping[str, str]) -> Literal["stdio", "http"]:
    raw = env.get("MCP_TRANSPORT", "").strip().lower() or "stdio"
    if raw not in ("stdio", "http"):
        raise ConfigError(f"MCP_TRANSPORT must be 'stdio' or 'http', got {raw!r}")
    return raw  # type: ignore[return-value]


@dataclass(frozen=True, slots=True)
class Settings:
    """Validated runtime configuration."""

    root_paths: tuple[Path, ...]
    max_results: int = DEFAULT_MAX_RESULTS
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    max_doc_chars: int = DEFAULT_MAX_DOC_CHARS
    timeout_s: float = DEFAULT_TIMEOUT_S
    cache_entries: int = DEFAULT_CACHE_ENTRIES
    transport: Literal["stdio", "http"] = "stdio"
    http_host: str = DEFAULT_HTTP_HOST
    http_port: int = DEFAULT_HTTP_PORT
    auth_token: str | None = None
    public_url: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        source: Mapping[str, str] = os.environ if env is None else env
        token = source.get("MCP_AUTH_TOKEN", "").strip() or None
        transport = _parse_transport(source)
        http_host = source.get("MCP_HTTP_HOST", "").strip() or DEFAULT_HTTP_HOST
        if transport == "http" and http_host not in LOOPBACK_HOSTS and not token:
            raise ConfigError(
                "MCP_AUTH_TOKEN is required when MCP_HTTP_HOST is not a loopback address"
            )
        return cls(
            root_paths=_parse_roots(source),
            max_results=_env_int(
                source, "MCP_MAX_RESULTS", DEFAULT_MAX_RESULTS, minimum=1, maximum=10_000
            ),
            max_file_bytes=_env_int(
                source,
                "MCP_MAX_FILE_BYTES",
                DEFAULT_MAX_FILE_BYTES,
                minimum=1024,
                maximum=1024 * 1024 * 1024,
            ),
            max_doc_chars=_env_int(
                source,
                "MCP_MAX_DOC_CHARS",
                DEFAULT_MAX_DOC_CHARS,
                minimum=500,
                maximum=1_000_000,
            ),
            timeout_s=_env_float(
                source, "MCP_TIMEOUT_S", DEFAULT_TIMEOUT_S, minimum=0.5, maximum=600.0
            ),
            cache_entries=_env_int(
                source, "MCP_CACHE_ENTRIES", DEFAULT_CACHE_ENTRIES, minimum=1, maximum=1024
            ),
            transport=_parse_transport(source),
            http_host=source.get("MCP_HTTP_HOST", "").strip() or DEFAULT_HTTP_HOST,
            http_port=_env_int(
                source, "MCP_HTTP_PORT", DEFAULT_HTTP_PORT, minimum=1, maximum=65_535
            ),
            auth_token=token,
            public_url=source.get("MCP_PUBLIC_URL", "").strip() or None,
        )
