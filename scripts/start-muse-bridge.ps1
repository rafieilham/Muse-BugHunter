param(
    [string]$HostAddr = $(if ($env:MUSE_BRIDGE_HOST) { $env:MUSE_BRIDGE_HOST } else { "127.0.0.1" }),
    [int]$Port = $(if ($env:MUSE_BRIDGE_PORT) { [int]$env:MUSE_BRIDGE_PORT } else { 8765 }),
    [string]$Scope = ""
)
$RepoDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Server = Join-Path $RepoDir "mcp/muse_bughunter/server.py"
$ArgsList = @($Server, "--transport", "http", "--host", $HostAddr, "--port", "$Port")
if ($Scope -ne "") {
    $ArgsList += @("--scope", $Scope)
}
& python @ArgsList
