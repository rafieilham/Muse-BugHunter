# Muse-BugHunter

Adaptasi tingkat produksi dari repositori 85-skill **Claude-BugHunter** yang dirancang ulang khusus untuk **Meta Muse AI (`muse.ai`)**, **Chrome Extension**, dan **Open Suite (Java Swing)** — 100% Python Standard Library (tanpa dependensi eksternal wajib), lengkap dengan *code-enforced guardrails*.

## Apa yang Berubah dari Muse-BugHunter?

| Komponen | Sebelumnya (Claude) | Sekarang (Muse-BugHunter) |
| :--- | :--- | :--- |
| Manifest Plugin | `.Muse-plugin/` | `.muse-plugin/plugin.json`, `.muse-plugin/marketplace.json`, dan `mcp_config.json` |
| Jembatan Agen | CLI `Muse -p` saja | **Dual-Transport MCP Server & REST Bridge** (`mcp/muse_bughunter/server.py`, `stdio` + `http://127.0.0.1:8765/mcp`) |
| Orkestrasi Engine | Hardcode `Muse` di `engine/agent.py` | Multi-backend: `MUSE_BACKEND=bridge` (Chrome/Open Suite), `MUSE_BACKEND=openai` (HTTP API), `MUSE_BACKEND=cli` (`MUSE_CLI_CMD`) |
| Penyimpanan Memori | `~/.Muse/bughunter/memory` | `~/.muse/bughunter/memory` (override via `BUGHUNTER_MEMORY_DIR`) |
| Integrasi Browser & Desktop | Tidak ada | `muse/chrome-bridge/` (Manifest V3) & `muse/open-suite-client/MuseBugHunterBridgeClient.java` (Java 11+) |
| CLI | `cbh` | `mbh` + `muse-bughunter-mcp` (tetap menyediakan alias `cbh`) |

## Mulai Cepat (3 Menit)

### 1. Pasang Skill & Konfigurasi Lokal
```bash
# macOS / Linux
bash scripts/install-muse.sh

# Windows PowerShell
pwsh ./scripts/install-muse.ps1
```

### 2. Jalankan Muse-BugHunter MCP & Guardrail Bridge
```bash
# Disarankan menyetel token autentikasi opsional dan file scope aktif:
export MUSE_BRIDGE_TOKEN="ganti-dengan-token-acak-anda"
bash scripts/start-muse-bridge.sh --scope ~/Targets/program-anda/scope.md
```
Verifikasi server aktif:
```bash
curl -s http://127.0.0.1:8765/health
```

### 3. Hubungkan ke Meta Muse AI / Chrome / Open Suite
- **Meta Muse AI (Custom Connector / MCP):** Arahkan ke `http://127.0.0.1:8765/mcp` (atau mode `stdio`: `python3 mcp/muse_bughunter/server.py --transport stdio`), lalu tempelkan isi `muse/MUSE_SYSTEM_PROMPT.md` ke instruksi sistem Muse AI.
- **Chrome Extension (Manifest V3):** Buka `chrome://extensions` -> aktifkan *Developer mode* -> *Load unpacked* -> pilih `muse/chrome-bridge/`.
- **Open Suite (Java Swing):** Tambahkan `muse/open-suite-client/MuseBugHunterBridgeClient.java` dan panggil `bridge.checkScopeOrThrow(url, scopePath)` sebelum membuka tab atau mengeksekusi aksi otomatis apa pun.

## 14 Tool MCP Terverifikasi di `muse-bughunter`
1. `scope_check` — Validasi *fail-closed* & *deny-wins* via `engine/scope.py`
2. `scope_import` — Impor scope HackerOne/Bugcrowd/Intigriti/YesWeHack atau teks mentah ke `scope.md`
3. `list_skills` — Indeks 85 `SKILL.md` (filter kategori/kata kunci)
4. `get_skill` — Pemuatan `SKILL.md` *on-demand* dengan paginasi baris & bagian
5. `recommend_skills` — Rekomendasi skill berdasarkan `vuln_class`, `tech`, dan `url` + starter probe aman-shell
6. `list_commands` — Daftar 16 slash workflow di `commands/*.md`
7. `get_command` — Memuat prosedur lengkap salah satu dari 16 command
8. `classify_url` — Klasifikasi deterministik pola URL ke kelas bug & laporan disclosed
9. `triage_finding` — Evaluasi deterministik **7-Question Gate** (`PASS` / `DOWNGRADE` / `KILL`)
10. `verify_finding` — Replay 1x *read-only GET* teredaksi & ber-rate-limit + corroboration deterministik (`lfi`/`sqli`/`open-redirect`/`xss`)
11. `render_report` — Draf laporan HackerOne / Bugcrowd / Intigriti / Generic yang otomatis disensor
12. `memory_lookup` — Rollup temuan per host & deteksi `dead-class` skip
13. `memory_record` — Pencatatan temuan terkonfirmasi terdeduplikasi ke `~/.muse/bughunter/memory`
14. `rate_limit_status` — Inspeksi token rate-limiter & circuit breaker per host

## Menjalankan Pengujian Otomatis
```bash
python3 -m unittest discover -s engine -p "test_*.py"
PYTHONPATH=engine python3 -m unittest discover -s tests -p "test_*.py"
python3 scripts/lint_skills.py
```

## Lisensi & Atribusi
Berbasis karya upstream **Claude-BugHunter** ([elementalsouls/Claude-BugHunter](https://github.com/elementalsouls/Claude-BugHunter)) oleh Sachin Sharma (MIT License — lihat `LICENSE`, `LICENSE-CONTENT`, dan `NOTICE`). Gunakan hanya pada aset yang memiliki otorisasi tertulis atau berada dalam cakupan resmi program bug bounty.
