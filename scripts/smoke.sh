#!/usr/bin/env bash
# Smoke test: build the image, start it, verify auth and the MCP handshake.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -f .env ]]; then
    set -a
    # shellcheck disable=SC1091
    . ./.env
    set +a
fi

: "${MCPDISK_TOKEN:?set MCPDISK_TOKEN (see .env.example)}"
PORT="${MCP_HTTP_PORT:-8000}"
BASE="http://127.0.0.1:${PORT}"

docker compose up -d --build
cleanup() {
    docker compose down
}
trap cleanup EXIT

for _ in $(seq 1 60); do
    if curl -fsS "${BASE}/healthz" >/dev/null 2>&1; then
        break
    fi
    sleep 1
done

echo "healthz: $(curl -fsS "${BASE}/healthz")"

code=$(curl -s -o /dev/null -w '%{http_code}' -X POST "${BASE}/mcp" \
    -H 'Content-Type: application/json' -d '{}')
if [[ "${code}" != "401" ]]; then
    echo "expected 401 without token, got ${code}"
    exit 1
fi
echo "unauthenticated request: 401"

initialize=$(curl -fsS -X POST "${BASE}/mcp" \
    -H "Authorization: Bearer ${MCPDISK_TOKEN}" \
    -H 'Content-Type: application/json' \
    -H 'Accept: application/json, text/event-stream' \
    -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"smoke","version":"1"}}}')
grep -q '"name":"mcpdisk"' <<<"${initialize}" || {
    echo "initialize failed: ${initialize}"
    exit 1
}
echo "initialize: ok"

tools=$(curl -fsS -X POST "${BASE}/mcp" \
    -H "Authorization: Bearer ${MCPDISK_TOKEN}" \
    -H 'Content-Type: application/json' \
    -H 'Accept: application/json, text/event-stream' \
    -d '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}')
for tool in list_directory search_files search_content read_file read_document stat_path; do
    grep -q "\"${tool}\"" <<<"${tools}" || {
        echo "tool missing from tools/list: ${tool}"
        exit 1
    }
done
echo "tools/list: ok"

call=$(curl -fsS -X POST "${BASE}/mcp" \
    -H "Authorization: Bearer ${MCPDISK_TOKEN}" \
    -H 'Content-Type: application/json' \
    -H 'Accept: application/json, text/event-stream' \
    -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"list_directory","arguments":{"path":"."}}}')
grep -q '"structuredContent"' <<<"${call}" || {
    echo "tool call failed: ${call}"
    exit 1
}
echo "tools/call: ok"
echo "smoke test passed"
