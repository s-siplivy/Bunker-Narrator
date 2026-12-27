# Shared helpers for the scripts in the repository root. Dot-source this file.

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvDir = Join-Path $RepoRoot '.venv'
$VenvPython = Join-Path $VenvDir 'Scripts\python.exe'

# Runs a program and throws if it exits with a non-zero code.
function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$File,
        [string[]]$Arguments = @()
    )
    # PS 5.1 turns redirected stderr into errors, so only the exit code decides.
    $ErrorActionPreference = 'Continue'
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "'$File $($Arguments -join ' ')' failed with exit code $LASTEXITCODE."
    }
}

# Creates .venv if needed and installs dependencies when pyproject.toml has changed.
function Initialize-Venv {
    if (-not (Test-Path -LiteralPath $VenvPython)) {
        $base = Get-Command python, py -CommandType Application -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($null -eq $base) { throw 'Python was not found on PATH.' }
        Write-Host 'Creating .venv'
        Invoke-Native $base.Source @('-m', 'venv', $VenvDir) | Out-Host
    }

    $stamp = Join-Path $VenvDir 'pyproject.sha256'
    $hash = (Get-FileHash -LiteralPath (Join-Path $RepoRoot 'pyproject.toml')).Hash
    if ((Test-Path -LiteralPath $stamp) -and ((Get-Content -LiteralPath $stamp) -eq $hash)) { return }

    Write-Host 'Installing dependencies'
    Push-Location -LiteralPath $RepoRoot
    try {
        Invoke-Native $VenvPython @('-m', 'pip', 'install', '--quiet', '-e', '.[dev]') | Out-Host
    } finally {
        Pop-Location
    }
    Set-Content -LiteralPath $stamp -Value $hash -Encoding ascii
}

# Throws a clear message when the Docker CLI is missing or the daemon is not running.
function Assert-DockerRunning {
    if ($null -eq (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Docker is not installed or not on PATH.'
    }
    $ErrorActionPreference = 'Continue'
    docker version 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker is not running. Start Docker Desktop and try again.'
    }
}
