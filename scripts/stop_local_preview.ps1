Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PidFile = Join-Path $ProjectRoot ".tmp\local-preview\processes.json"

if (-not (Test-Path -LiteralPath $PidFile)) {
    exit 0
}

$processes = Get-Content -LiteralPath $PidFile -Raw | ConvertFrom-Json
$expectedCommand = @{
    web = "manage.py runserver"
    worker = "run_notification_worker.ps1"
    tunnel = "cloudflared"
}

foreach ($name in $expectedCommand.Keys) {
    $processId = $processes.$name
    if (-not $processId) {
        continue
    }
    $process = Get-CimInstance Win32_Process -Filter "ProcessId = $processId" -ErrorAction SilentlyContinue
    $belongsToPreview = $process -and $process.CommandLine -match $expectedCommand[$name]
    if ($name -ne "tunnel") {
        $belongsToPreview = $belongsToPreview -and $process.CommandLine -match [regex]::Escape($ProjectRoot)
    }
    if ($belongsToPreview) {
        Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
    }
}

Remove-Item -LiteralPath $PidFile -Force
