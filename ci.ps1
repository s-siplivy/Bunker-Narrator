<#
.SYNOPSIS
Local CI: ruff check, ruff format check and tests. Stops at the first failed step.

.PARAMETER Docker
Also build the Docker image locally, for the platform of this PC.

.EXAMPLE
.\ci.ps1 -Docker
#>
param(
    [switch]$Docker
)

. (Join-Path $PSScriptRoot 'scripts\common.ps1')

$step = 'setup'
Push-Location -LiteralPath $RepoRoot
try {
    Initialize-Venv

    $step = 'ruff check'
    Write-Host "== $step"
    Invoke-Native $VenvPython @('-m', 'ruff', 'check', '.')

    $step = 'ruff format --check'
    Write-Host "== $step"
    Invoke-Native $VenvPython @('-m', 'ruff', 'format', '--check', '.')

    $step = 'pytest'
    Write-Host "== $step"
    Invoke-Native $VenvPython @('-m', 'pytest')

    if ($Docker) {
        $step = 'docker build'
        Write-Host "== $step"
        Assert-DockerRunning
        Invoke-Native docker @('build', '--tag', 'bunker-narrator:ci', '.')
    }
} catch {
    Write-Host "CI FAILED at step: $step" -ForegroundColor Red
    Write-Host $_
    exit 1
} finally {
    Pop-Location
}
Write-Host 'CI passed' -ForegroundColor Green
exit 0
