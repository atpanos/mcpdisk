# mcpdisk

Read-only filesystem search server for MCP. Python 3.13, `uv`, official
`mcp` SDK v2.

The project is built step by step; step 01 (project skeleton, root allowlist,
directory listing) is complete.

## Current tools

| Tool | Purpose |
|---|---|
| `list_directory` | list entries below a path, depth-limited |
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

Every path is validated against `MCPDISK_ROOTS`; anything outside is
rejected. Symlinks are reported but never followed. There are no write
operations.
