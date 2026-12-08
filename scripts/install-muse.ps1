# install-muse.ps1 - Pasang skill, command, dan konfigurasi Muse-BugHunter ke %USERPROFILE%\.muse
$ErrorActionPreference = "Stop"
$RepoDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$MuseHome = if ($env:MUSE_HOME) { $env:MUSE_HOME } else { Join-Path $HOME ".muse" }

New-Item -ItemType Directory -Force -Path (Join-Path $MuseHome "skills") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $MuseHome "commands") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $MuseHome "bughunter/memory") | Out-Null

Write-Host "[*] Menyalin 85 skill ke $MuseHome\skills ..."
Copy-Item -Recurse -Force (Join-Path $RepoDir "skills\*") (Join-Path $MuseHome "skills")

Write-Host "[*] Menyalin 16 workflow command ke $MuseHome\commands ..."
Copy-Item -Recurse -Force (Join-Path $RepoDir "commands\*") (Join-Path $MuseHome "commands")

Write-Host "[*] Memasang CLI mbh/cbh (editable, tanpa dependensi eksternal)..."
$pyExe = $null
foreach ($candidate in 'py', 'python', 'python3') {
  if (Get-Command $candidate -ErrorAction SilentlyContinue) { $pyExe = $candidate; break }
}
if ($pyExe) {
  if ($pyExe -eq 'py') { & py -3 -m pip install --no-deps --no-build-isolation -e $RepoDir >$null 2>&1 }
  else { & $pyExe -m pip install --no-deps --no-build-isolation -e $RepoDir >$null 2>&1 }
  if ($LASTEXITCODE -ne 0) { Write-Host "    (pip install gagal - lanjutkan tanpa CLI mbh/cbh)" }
} else {
  Write-Host "    (Python tidak ditemukan - lewati pemasangan CLI mbh/cbh)"
}

Write-Host ""
Write-Host "[+] Instalasi Muse-BugHunter selesai!"
Write-Host "    1. Jalankan bridge: pwsh $RepoDir\scripts\start-muse-bridge.ps1 -Scope C:\path\to\scope.md"
Write-Host "    2. Sambungkan Meta Muse AI MCP Connector ke: http://127.0.0.1:8765/mcp"
Write-Host "    3. Muat Chrome Extension unpacked dari: $RepoDir\muse\chrome-bridge"
Write-Host "    4. Salin system prompt dari: $RepoDir\muse\MUSE_SYSTEM_PROMPT.md"
