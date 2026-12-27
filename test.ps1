<#
.SYNOPSIS
Runs the tests. All arguments go to pytest; paths are relative to the repository root.

.EXAMPLE
.\test.ps1 -k health -v
#>

. (Join-Path $PSScriptRoot 'scripts\common.ps1')

$code = 1
Push-Location -LiteralPath $RepoRoot
try {
    Initialize-Venv
    $ErrorActionPreference = 'Continue'
    & $VenvPython -m pytest @args
    $code = $LASTEXITCODE
} catch {
    Write-Host $_ -ForegroundColor Red
} finally {
    Pop-Location
}
exit $code
