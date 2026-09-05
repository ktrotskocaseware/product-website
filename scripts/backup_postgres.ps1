<#
.SYNOPSIS
Creates a PostgreSQL custom-format backup from the running Docker Compose service.

.DESCRIPTION
The backup is intentionally written outside the database container so it survives
container replacement. Copy the resulting file to encrypted off-host storage.
#>
[CmdletBinding()]
param(
    [string]$BackupDirectory = ".\\backups"
)

$ErrorActionPreference = "Stop"
$resolvedDirectory = [System.IO.Path]::GetFullPath($BackupDirectory)
New-Item -ItemType Directory -Force -Path $resolvedDirectory | Out-Null

$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$destination = Join-Path $resolvedDirectory "ks-klimat-postgres-$timestamp.dump"
$containerId = (docker compose ps -q postgres).Trim()
if (-not $containerId) {
    throw "PostgreSQL Compose service is not running. Start it before creating a backup."
}

docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/ks-klimat.dump'
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed." }

try {
    docker cp "$containerId`:/tmp/ks-klimat.dump" $destination
    if ($LASTEXITCODE -ne 0) { throw "Could not copy the backup from the PostgreSQL container." }
}
finally {
    docker compose exec -T postgres rm -f /tmp/ks-klimat.dump | Out-Null
}

Write-Output "Backup created: $destination"
