# Muse-BugHunter Dual-Transport MCP Server & Guardrail Bridge

Server MCP & REST Bridge tanpa dependensi eksternal (100% Python Standard Library) yang mengekspos seluruh 85 skill, 16 command, scope gate, 7-Question triage, read-only verifier, dan report renderer ke **Meta Muse AI**, **Chrome Extension**, dan **Open Suite**.

## Mode Transport

### 1. Mode HTTP / Streamable MCP (Direkomendasikan untuk Meta Muse AI, Chrome, Open Suite)
```bash
python3 mcp/muse_bughunter/server.py --transport http --host 127.0.0.1 --port 8765 --scope ~/Targets/acme/scope.md
```
- **Endpoint MCP (JSON-RPC 2.0):** `POST http://127.0.0.1:8765/mcp`
- **Health Check:** `GET http://127.0.0.1:8765/health`
- **REST API:** `/api/scope/check`, `/api/scope/import`, `/api/skills`, `/api/skill/<name>`, `/api/commands`, `/api/command/<name>`, `/api/recommend`, `/api/classify`, `/api/triage`, `/api/verify`, `/api/report`, `/api/memory/<host>`, `/api/memory/record`, `/api/rate-limit`, `/api/rate-limit/<host>`, `/api/tasks` (POST buat tugas baru), `/api/tasks/next` (ambil tugas berikut untuk agen bridge), `/api/tasks/<id>` (status tugas), `/api/tasks/<id>/result` (POST hasil tugas).

### 2. Mode stdio (MCP Client Standar)
```bash
python3 mcp/muse_bughunter/server.py --transport stdio
```

## Pengaman Wajib (Code-Enforced Guardrails)
- **Loopback-only by default:** Menolak bind selain `127.0.0.1`/`localhost`/`::1` kecuali `--allow-remote` DAN environment variable `MUSE_BRIDGE_TOKEN` aktif.
- **Bearer Auth:** Jika `MUSE_BRIDGE_TOKEN` disetel, semua endpoint selain `/health` wajib membawa `Authorization: Bearer <token>`.
- **CORS Allowlist:** Hanya mengizinkan `https://muse.ai`, `chrome-extension://*`, `moz-extension://*`, dan `http://127.0.0.1:*` / `http://localhost:*` (plus origin tambahan via `MUSE_CORS_ALLOW`).
- **Rate Limiter:** Token-bucket per host (`MUSE_RATE_RPS=2.0`, `MUSE_RATE_BURST=5.0`).
- **Redacted Audit Log:** Disimpan di `~/.muse/bughunter/audit.jsonl` dengan sensor otomatis token/cookie/kredensial.
