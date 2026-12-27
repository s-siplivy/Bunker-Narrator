<#
.SYNOPSIS
Runs the app locally with auto-reload, creating .venv first if needed.

.PARAMETER Port
Port to listen on. The server listens on all interfaces, so a phone on the LAN can open it.

.EXAMPLE
.\dev.ps1 -Port 8001
#>
param(
    [int]$Port = 8000
)

. (Join-Path $PSScriptRoot 'scripts\common.ps1')

Push-Location -LiteralPath $RepoRoot
try {
    Initialize-Venv
    Invoke-Native $VenvPython @(
        '-m', 'uvicorn', '--factory', 'app.main:create_app',
        '--reload', '--reload-dir', 'app',
        '--host', '0.0.0.0', '--port', "$Port"
    )
} catch {
    Write-Host $_ -ForegroundColor Red
    exit 1
} finally {
    Pop-Location
}
exit 0
