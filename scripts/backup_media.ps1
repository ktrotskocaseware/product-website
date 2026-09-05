<#
.SYNOPSIS
Copies the production media volume out of the running Compose gateway container.

.DESCRIPTION
This backs up uploaded product images and other MEDIA_ROOT files. Keep the output
with the PostgreSQL dump from the same backup window in encrypted off-host storage.
#>
[CmdletBinding()]
param(
    [string]$BackupDirectory = ".\\backups"
)

$ErrorActionPreference = "Stop"
$resolvedDirectory = [System.IO.Path]::GetFullPath($BackupDirectory)
New-Item -ItemType Directory -Force -Path $resolvedDirectory | Out-Null

$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$destination = Join-Path $resolvedDirectory "ks-klimat-media-$timestamp"
$containerId = (docker compose ps -q gateway).Trim()
if (-not $containerId) {
    throw "Gateway Compose service is not running. Start it before creating a media backup."
}

docker cp "$containerId`:/app/media" $destination
if ($LASTEXITCODE -ne 0) {
    throw "Could not copy the media volume from the gateway container."
}

Write-Output "Media backup created: $destination"
