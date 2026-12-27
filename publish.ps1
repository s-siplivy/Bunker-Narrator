<#
.SYNOPSIS
Runs CI, then builds the linux/arm64 image and pushes it with the tags <Version> and latest.

.DESCRIPTION
Needs a clean git tree, a running Docker and a prior 'docker login'.

.PARAMETER Version
Image tag such as 0.1.0. Required.

.PARAMETER Image
Image name without a tag, such as yourname/bunker-narrator.
Defaults to BUNKER_IMAGE from the .env file.

.PARAMETER DryRun
Run the checks and CI, print the docker command and do not run it.

.EXAMPLE
.\publish.ps1 -Version 0.1.0
#>
param(
    [string]$Version,
    [string]$Image,
    [switch]$DryRun
)

. (Join-Path $PSScriptRoot 'scripts\common.ps1')

# Returns the value of BUNKER_IMAGE from .env, or an empty string.
function Get-ImageFromEnvFile {
    $path = Join-Path $RepoRoot '.env'
    if (-not (Test-Path -LiteralPath $path)) { return '' }
    $value = ''
    foreach ($line in Get-Content -LiteralPath $path -Encoding UTF8) {
        if ($line -match '^\s*BUNKER_IMAGE\s*=(.*)$') {
            $value = $Matches[1].Trim().Trim('"', "'")
        }
    }
    return $value
}

Push-Location -LiteralPath $RepoRoot
try {
    if ($Version -cnotmatch '\A\d+\.\d+\.\d+\z') {
        throw "-Version is required and must look like 0.1.0 (got '$Version')."
    }

    if (-not $Image) { $Image = Get-ImageFromEnvFile }
    if (-not $Image) {
        throw 'No image name. Pass -Image or set BUNKER_IMAGE in .env.'
    }
    if ($Image -cnotmatch '\A[a-z0-9._/:-]+\z' -or ($Image -split '/')[-1].Contains(':')) {
        throw "'$Image' is not a valid image name. Use lower case and no tag, such as yourname/bunker-narrator."
    }

    $changes = Invoke-Native git @('status', '--porcelain')
    if ($changes) {
        throw 'The git tree has uncommitted changes. Commit or stash them first.'
    }

    if (-not $DryRun) { Assert-DockerRunning }

    & (Join-Path $RepoRoot 'ci.ps1')
    if ($LASTEXITCODE -ne 0) { throw 'CI failed; nothing was published.' }

    $buildArgs = @(
        'buildx', 'build',
        '--platform', 'linux/arm64',
        # A cached layer would keep old versions of the libraries that parse uploaded photos.
        '--pull', '--no-cache',
        '--tag', "${Image}:$Version",
        '--tag', "${Image}:latest",
        '--push', '.'
    )
    if ($DryRun) {
        Write-Host "Dry run, not executed: docker $($buildArgs -join ' ')"
    } else {
        Invoke-Native docker $buildArgs
        Write-Host "Published ${Image}:$Version and ${Image}:latest" -ForegroundColor Green
    }
} catch {
    Write-Host $_ -ForegroundColor Red
    exit 1
} finally {
    Pop-Location
}
exit 0
