# Open Suite Java Guardrail Client (`MuseBugHunterBridgeClient.java`)

Klien Java 11+ tanpa dependensi JAR eksternal (`java.net.http.HttpClient`) untuk menghubungkan aplikasi desktop **Open Suite (Java Swing)** dengan **Muse-BugHunter Local Bridge**.

## Cara Menggunakan di Open Suite
1. Salin `MuseBugHunterBridgeClient.java` ke folder sumber Java proyek Open Suite Anda.
2. Sebelum Open Suite membuka tab baru atau mengeksekusi aksi klik/request dari Muse AI, panggil:
   ```java
   MuseBugHunterBridgeClient bridge = new MuseBugHunterBridgeClient();
   bridge.checkScopeOrThrow(targetUrl, "/path/to/scope.md");
   ```
   Jika target berada di luar scope atau file scope belum disetel, method ini melempar `ScopeViolationException` (fail-closed) sehingga aksi otomatis langsung dibatalkan.
