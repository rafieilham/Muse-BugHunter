#!/usr/bin/env bash
# install-muse.sh — Pasang skill, command, dan konfigurasi Muse-BugHunter ke ~/.muse/
set -euo pipefail
REPO_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )/.." && pwd )"
MUSE_HOME="${MUSE_HOME:-$HOME/.muse}"

mkdir -p "${MUSE_HOME}/skills" "${MUSE_HOME}/commands" "${MUSE_HOME}/bughunter/memory"

echo "[*] Menyalin 85 skill ke ${MUSE_HOME}/skills/ ..."
cp -R "${REPO_DIR}/skills/"* "${MUSE_HOME}/skills/"

echo "[*] Menyalin 16 workflow command ke ${MUSE_HOME}/commands/ ..."
cp -R "${REPO_DIR}/commands/"* "${MUSE_HOME}/commands/"

echo "[*] Memasang CLI mbh/cbh (editable, tanpa dependensi eksternal)..."
if command -v python3 >/dev/null 2>&1; then
  python3 -m pip install --no-deps --no-build-isolation -e "${REPO_DIR}" >/dev/null 2>&1 || true
fi

echo ""
echo "[+] Instalasi Muse-BugHunter selesai!"
echo "    1. Jalankan bridge lokal: bash ${REPO_DIR}/scripts/start-muse-bridge.sh --scope /path/to/scope.md"
echo "    2. Sambungkan Meta Muse AI MCP Connector ke: http://127.0.0.1:8765/mcp"
echo "    3. Pasang ekstensi Chrome (opsional): muat unpacked folder ${REPO_DIR}/muse/chrome-bridge"
echo "    4. Salin system prompt dari: ${REPO_DIR}/muse/MUSE_SYSTEM_PROMPT.md"
