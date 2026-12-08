# Template Goals untuk Meta Muse AI (Muse-BugHunter)

Salin salah satu template di bawah ke fitur **Goals** atau prompt awal Meta Muse AI setelah konektor MCP `http://127.0.0.1:8765/mcp` terhubung.

---

## Goal 1 — Kunci Scope Program HackerOne / Bugcrowd
> "Baca daftar In-Scope dan Out-of-Scope dari halaman program bug bounty yang sedang terbuka di tab browser ini. Panggil tool `scope_import` dengan parameter `text` dan simpan ke `~/Targets/<nama-program>/scope.md` dengan `set_active: true`. Tampilkan daftar aset yang masuk bagian `Needs manual review` agar saya tinjau secara manual sebelum pengujian dimulai."

## Goal 2 — Recon Permukaan Serangan Berbasis Browser (Pasif + Klasifikasi)
> "Panggil `scope_check` pada URL tab aktif terlebih dahulu. Jika `IN-SCOPE`, analisis DOM halaman, form, parameter query, rute SPA, dan endpoint API (`fetch`/`XHR`) yang terlihat di halaman aktif. Jalankan `classify_url` untuk 5 endpoint paling menarik, lalu panggil `recommend_skills` dan tampilkan rencana pengujian beserta maksimal 2 `SKILL.md` yang dimuat lewat `get_skill`."

## Goal 3 — Pemburuan Terarah per Kelas Kerentanan (Contoh: IDOR / OAuth / GraphQL)
> "Jalankan `/hunt` pada endpoint target yang telah lulus `scope_check`. Panggil `get_skill(name='hunt-idor')` (atau `hunt-oauth` / `hunt-graphql`) dan ikuti checklist pengujian terkendali menggunakan akun uji coba saya. Catat perbedaan status HTTP dan respons tanpa menyentuh akun pengguna lain."

## Goal 4 — Verifikasi Anti False Positive & Draf Laporan HackerOne
> "Jalankan `verify_finding` (bila GET idempoten) untuk mendapatkan bukti replay teredaksi, lalu evaluasi temuan melalui `triage_finding` (7-Question Gate). Hanya jika vonis `PASS` atau `DOWNGRADE`, panggil `render_report(platform='hackerone')` dan pastikan seluruh cookie, JWT, dan API key telah disensor."

## Goal 5 — Memori & Hindari Pengujian Berulang (Dead-Class Skip)
> "Sebelum menguji target `api.example.com`, panggil `memory_lookup(host='api.example.com')` untuk mengecek temuan yang sudah dikonfirmasi sebelumnya atau kelas kerentanan yang sudah berulang kali negatif pada stack teknologi yang sama."
