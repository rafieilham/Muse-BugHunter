# Muse-BugHunter Chrome Extension (Manifest V3)

Ekstensi jembatan resmi antara browser Chrome / Meta Muse AI dan server lokal `Muse-BugHunter` (`http://127.0.0.1:8765`).

## Fitur
- **Scope Guard Real-Time:** Memeriksa setiap URL tab aktif melalui `POST /api/scope/check` (`engine/scope.py`, fail-closed & deny-wins) dan menampilkan lencana `IN` (hijau) atau `OUT` (merah) + banner peringatan blokir.
- **Pemuat 85 SKILL.md Sekali Klik:** Cari skill (`idor`, `oauth`, `graphql`, `ssrf`, dll.) lalu injeksikan langsung ke kolom prompt `https://muse.ai` atau salin otomatis ke clipboard.
- **Klasifikasi Tab Aktif:** Memanggil `POST /api/classify` untuk memetakan URL tab aktif ke skill `hunt-*` yang relevan.

## Cara Memasang
1. Jalankan bridge lokal: `bash scripts/start-muse-bridge.sh --scope ~/Targets/<program>/scope.md`
2. Buka `chrome://extensions`, aktifkan **Developer mode**.
3. Klik **Load unpacked** lalu pilih folder `muse/chrome-bridge/`.
