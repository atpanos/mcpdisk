# mcpdisk

Read-only filesystem search server for MCP. Python 3.13, `uv`, official
`mcp` SDK v2.

The project is built step by step; steps 01 (project skeleton, root
allowlist, directory listing), 02 (file search with ignore rules),
03 (text reads with line ranges), 04 (content search), 05 (PDF paging and
document search), 06 (Office documents), 07 (notebooks, mail, subtitles,
HTML, SQLite, archives) and 08 (HTTP transport with bearer auth) are
complete.

## Current tools

| Tool | Purpose |
|---|---|
| `list_directory` | list entries below a path, depth-limited |
| `search_files` | find files/directories by glob, with ignore rules |
| `read_file` | read text with line ranges and encoding fallback |
| `read_document` | read documents and archives section by section |
| `search_content` | search text contents by literal or regex, with context |
| `stat_path` | metadata plus text/binary classification |

## Development

```sh
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Run over stdio:

```sh
MCPDISK_ROOTS=/home/panos/prj uv run python -m mcpdisk
```

Run over Streamable HTTP:

```sh
MCPDISK_ROOTS=/home/panos/prj MCP_TRANSPORT=http \
  MCP_AUTH_TOKEN=change-me MCP_HTTP_PORT=8000 uv run python -m mcpdisk
curl http://127.0.0.1:8000/healthz
```

The HTTP endpoint is `/mcp` and requires `Authorization: Bearer <token>`.
Bind to a loopback address unless a reverse proxy with TLS sits in front.

Every path is validated against `MCPDISK_ROOTS`; anything outside is
rejected. Symlinks are reported but never followed. There are no write
operations.
