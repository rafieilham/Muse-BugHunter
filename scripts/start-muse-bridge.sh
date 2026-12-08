#!/usr/bin/env bash
set -euo pipefail
REPO_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )/.." && pwd )"
HOST="${MUSE_BRIDGE_HOST:-127.0.0.1}"
PORT="${MUSE_BRIDGE_PORT:-8765}"
exec python3 "${REPO_DIR}/mcp/muse_bughunter/server.py" \
  --transport http \
  --host "${HOST}" \
  --port "${PORT}" \
  "$@"
