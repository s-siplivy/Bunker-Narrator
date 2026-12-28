<#
.SYNOPSIS
Runs CI, then builds the linux/arm64 image and pushes it with a version tag and a moving tag.

.DESCRIPTION
The tags are <Version> and latest. With a tag prefix they are <TagPrefix>-<Version> and <TagPrefix>,
so that one Docker Hub repository can hold several apps.
Needs a clean git tree, a running Docker and a prior 'docker login'.

.PARAMETER Version
Version such as 0.1.0. Required.

.PARAMETER Image
Image name without a tag, such as yourname/bunker-narrator.
Defaults to BUNKER_IMAGE from the .env file.

.PARAMETER TagPrefix
Prefix of the tags, such as bunker-narrator. Defaults to BUNKER_TAG_PREFIX from the .env file.
Pass '' to publish without a prefix.

.PARAMETER DryRun
Run the checks and CI, print the docker command and do not run it.

.EXAMPLE
.\publish.ps1 -Version 0.1.0

.EXAMPLE
.\publish.ps1 -Version 0.1.0 -Image yourname/apps -TagPrefix bunker-narrator
#>
param(
    [string]$Version,
    [string]$Image,
    [string]$TagPrefix,
    [switch]$DryRun
)

. (Join-Path $PSScriptRoot 'scripts\common.ps1')

# Returns a value from .env, or an empty string.
function Get-EnvFileValue {
    param([Parameter(Mandatory = $true)][string]$Name)
    $path = Join-Path $RepoRoot '.env'
    if (-not (Test-Path -LiteralPath $path)) { return '' }
    $value = ''
    foreach ($line in Get-Content -LiteralPath $path -Encoding UTF8) {
        if ($line -match "^\s*$Name\s*=(.*)$") {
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

    if (-not $Image) { $Image = Get-EnvFileValue 'BUNKER_IMAGE' }
    if (-not $Image) {
        throw 'No image name. Pass -Image or set BUNKER_IMAGE in .env.'
    }
    if ($Image -cnotmatch '\A[a-z0-9._/:-]+\z' -or ($Image -split '/')[-1].Contains(':')) {
        throw "'$Image' is not a valid image name. Use lower case and no tag, such as yourname/bunker-narrator."
    }

    if (-not $PSBoundParameters.ContainsKey('TagPrefix')) {
        $TagPrefix = Get-EnvFileValue 'BUNKER_TAG_PREFIX'
    }
    if ($TagPrefix -and $TagPrefix -cnotmatch '\A[a-z0-9][a-z0-9._-]{0,99}\z') {
        throw "'$TagPrefix' is not a valid tag prefix. Use lower case, such as bunker-narrator."
    }
    $versionTag = if ($TagPrefix) { "${Image}:$TagPrefix-$Version" } else { "${Image}:$Version" }
    $movingTag = if ($TagPrefix) { "${Image}:$TagPrefix" } else { "${Image}:latest" }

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
        '--tag', $versionTag,
        '--tag', $movingTag,
        '--push', '.'
    )
    if ($DryRun) {
        Write-Host "Dry run, not executed: docker $($buildArgs -join ' ')"
    } else {
        Invoke-Native docker $buildArgs
        Write-Host "Published $versionTag and $movingTag" -ForegroundColor Green
    }
} catch {
    Write-Host $_ -ForegroundColor Red
    exit 1
} finally {
    Pop-Location
}
exit 0
