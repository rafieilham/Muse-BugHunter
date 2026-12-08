# install-muse.ps1 - Pasang skill, command, dan konfigurasi Muse-BugHunter ke %USERPROFILE%\.muse$ErrorActionPreference = "Stop"
$RepoDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$MuseHome = if ($env:MUSE_HOME) { $env:MUSE_HOME } else { Join-Path $HOME ".muse" }

New-Item -ItemType Directory -Force -Path (Join-Path $MuseHome "skills") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $MuseHome "commands") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $MuseHome "bughunter/memory") | Out-Null

Write-Host "[*] Menyalin 85 skill ke $MuseHome\skills ..."
Copy-Item -Recurse -Force (Join-Path $RepoDir "skills\*") (Join-Path $MuseHome "skills")

Write-Host "[*] Menyalin 16 workflow command ke $MuseHome\commands ..."
Copy-Item -Recurse -Force (Join-Path $RepoDir "commands\*") (Join-Path $MuseHome "commands")

Write-Host ""
Write-Host "[+] Instalasi Muse-BugHunter selesai!"
Write-Host "    1. Jalankan bridge: pwsh $RepoDir\scripts\start-muse-bridge.ps1 -Scope C:\path\to\scope.md"
Write-Host "    2. Sambungkan Meta Muse AI MCP Connector ke: http://127.0.0.1:8765/mcp"
Write-Host "    3. Muat Chrome Extension unpacked dari: $RepoDir\muse\chrome-bridge"
Write-Host "    4. Salin system prompt dari: $RepoDir\muse\MUSE_SYSTEM_PROMPT.md"
