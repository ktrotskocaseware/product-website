<#
.SYNOPSIS
Restores a PostgreSQL backup into the running Docker Compose database.

.DESCRIPTION
This is destructive: it removes and replaces database objects in the target DB.
Use it only for a stopped maintenance window or an isolated restore verification.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [switch]$ConfirmRestore
)

$ErrorActionPreference = "Stop"
if (-not $ConfirmRestore) {
    throw "Restore is destructive. Re-run with -ConfirmRestore after verifying the target environment."
}

$source = [System.IO.Path]::GetFullPath($BackupFile)
if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
    throw "Backup file does not exist: $source"
}

$containerId = (docker compose ps -q postgres).Trim()
if (-not $containerId) {
    throw "PostgreSQL Compose service is not running."
}

docker cp $source "$containerId`:/tmp/ks-klimat-restore.dump"
if ($LASTEXITCODE -ne 0) { throw "Could not copy the backup into the PostgreSQL container." }

try {
    docker compose exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner /tmp/ks-klimat-restore.dump'
    if ($LASTEXITCODE -ne 0) { throw "pg_restore failed." }
}
finally {
    docker compose exec -T postgres rm -f /tmp/ks-klimat-restore.dump | Out-Null
}

Write-Output "Restore completed from: $source"
