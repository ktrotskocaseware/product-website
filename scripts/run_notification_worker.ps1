param(
    [int]$IntervalSeconds = 5
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot "venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python virtual environment not found: $Python"
}

while ($true) {
    & $Python manage.py process_notification_outbox
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Notification worker exited with code $LASTEXITCODE. Retrying in $IntervalSeconds seconds."
    }
    Start-Sleep -Seconds $IntervalSeconds
}
