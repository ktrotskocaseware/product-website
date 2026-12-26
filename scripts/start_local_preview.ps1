param(
    [switch]$SkipTelegramWebhook
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot "venv\Scripts\python.exe"
$WorkerScript = Join-Path $PSScriptRoot "run_notification_worker.ps1"
$StopScript = Join-Path $PSScriptRoot "stop_local_preview.ps1"
$EnvFile = Join-Path $ProjectRoot ".env"
$LogDirectory = Join-Path $ProjectRoot ".tmp\local-preview"
$PidFile = Join-Path $LogDirectory "processes.json"

function Import-DotEnv([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) {
        return
    }

    foreach ($line in Get-Content -LiteralPath $Path) {
        if ($line -notmatch '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') {
            continue
        }
        $name = $Matches[1]
        $value = $Matches[2]
        if (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'"))) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        Set-Item -Path "Env:$name" -Value $value
    }
}

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python virtual environment not found: $Python"
}
$CloudflaredCommand = Get-Command cloudflared -ErrorAction SilentlyContinue
if ($CloudflaredCommand) {
    $Cloudflared = $CloudflaredCommand.Source
} else {
    $Cloudflared = "C:\Program Files (x86)\cloudflared\cloudflared.exe"
}
if (-not (Test-Path -LiteralPath $Cloudflared)) {
    throw "cloudflared is not installed. Install Cloudflare.cloudflared with winget first."
}

Import-DotEnv $EnvFile
$env:PYTHONUTF8 = "1"
$env:DJANGO_ENV = if ($env:DJANGO_ENV) { $env:DJANGO_ENV } else { "local" }
$env:DEBUG = if ($env:DEBUG) { $env:DEBUG } else { "True" }
# The preview address is public, so the well-known development key is not safe.
if (-not $env:SECRET_KEY -or $env:SECRET_KEY -eq "dev-insecure-secret-key-change-me") {
    $env:SECRET_KEY = [guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")
}
$env:ALLOWED_HOSTS = "127.0.0.1,localhost,.trycloudflare.com"
# The tunnel terminates TLS and forwards X-Forwarded-Proto, so tell Django to
# trust it; otherwise Django thinks every request is plain HTTP and rejects
# same-origin POSTs (login, OAuth, order forms) with a CSRF Origin mismatch.
$env:SECURE_PROXY_SSL_HEADER_ENABLED = "True"
# The tunnel hostname is a random *.trycloudflare.com subdomain every run, so
# it can never be a fixed setting; trust the whole subdomain for CSRF's
# Origin check the same way ALLOWED_HOSTS already does.
$env:CSRF_TRUSTED_ORIGINS = "https://*.trycloudflare.com"
$env:TELEGRAM_NOTIFICATIONS_ENABLED = if ($env:TELEGRAM_NOTIFICATIONS_ENABLED) { $env:TELEGRAM_NOTIFICATIONS_ENABLED } else { "False" }

New-Item -ItemType Directory -Force -Path $LogDirectory | Out-Null
$null = & $StopScript
$webLog = Join-Path $LogDirectory "django.log"
$webErrorLog = Join-Path $LogDirectory "django-error.log"
$workerLog = Join-Path $LogDirectory "worker.log"
$workerErrorLog = Join-Path $LogDirectory "worker-error.log"
$tunnelOutputLog = Join-Path $LogDirectory "cloudflared-output.log"
$tunnelErrorLog = Join-Path $LogDirectory "cloudflared-error.log"
foreach ($log in @($webLog, $webErrorLog, $workerLog, $workerErrorLog, $tunnelOutputLog, $tunnelErrorLog)) {
    Set-Content -LiteralPath $log -Value ""
}

& $Python manage.py migrate --noinput
if ($LASTEXITCODE -ne 0) {
    throw "Database migrations failed."
}

$web = $null
$worker = $null
$tunnel = $null
try {
    $tunnel = Start-Process -FilePath $Cloudflared -ArgumentList @("tunnel", "--url", "http://127.0.0.1:8000") -WorkingDirectory $ProjectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $tunnelOutputLog -RedirectStandardError $tunnelErrorLog

    $publicUrl = $null
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        Start-Sleep -Seconds 1
        $tunnelOutput = (Get-Content -LiteralPath $tunnelOutputLog -Raw) + (Get-Content -LiteralPath $tunnelErrorLog -Raw)
        $match = [regex]::Match(
            $tunnelOutput,
            'Your quick Tunnel has been created![\s\S]*?(https://[a-z0-9-]+\.trycloudflare\.com)'
        )
        if ($match.Success) {
            $publicUrl = $match.Groups[1].Value
            break
        }
    }
    if (-not $publicUrl) {
        throw "Cloudflare Tunnel did not return a public URL. See $tunnelOutputLog and $tunnelErrorLog"
    }
    # A Quick Tunnel receives HTTPS publicly but forwards HTTP to Django.  Giving
    # Django the public base URL keeps canonical links and Telegram links usable.
    $env:SITE_URL = $publicUrl
    $web = Start-Process -FilePath $Python -ArgumentList @("manage.py", "runserver", "127.0.0.1:8000", "--noreload") -WorkingDirectory $ProjectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $webLog -RedirectStandardError $webErrorLog
    $worker = Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $WorkerScript) -WorkingDirectory $ProjectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $workerLog -RedirectStandardError $workerErrorLog
    [pscustomobject]@{ web = $web.Id; worker = $worker.Id; tunnel = $tunnel.Id } | ConvertTo-Json | Set-Content -LiteralPath $PidFile

    $canConfigureWebhook = -not $SkipTelegramWebhook -and $env:TELEGRAM_NOTIFICATIONS_ENABLED -eq "True" -and $env:TELEGRAM_BOT_TOKEN -and $env:TELEGRAM_WEBHOOK_SECRET
    if ($canConfigureWebhook) {
        $webhookUrl = "$publicUrl/telegram/webhook/$($env:TELEGRAM_WEBHOOK_SECRET)/"
        $body = @{ url = $webhookUrl; secret_token = $env:TELEGRAM_WEBHOOK_SECRET; allowed_updates = @("message") } | ConvertTo-Json -Compress
        $webhookConfigured = $false
        for ($attempt = 0; $attempt -lt 60; $attempt++) {
            try {
                $result = Invoke-RestMethod -Method Post -Uri "https://api.telegram.org/bot$($env:TELEGRAM_BOT_TOKEN)/setWebhook" -ContentType "application/json" -Body $body
                if ($result.ok) {
                    $webhookConfigured = $true
                    break
                }
            } catch {
                Start-Sleep -Seconds 2
            }
        }
        if (-not $webhookConfigured) {
            throw "Telegram did not accept the webhook after two minutes."
        }
        Write-Host "Telegram webhook configured."
    } elseif (-not $SkipTelegramWebhook) {
        Write-Warning "Telegram webhook skipped: set TELEGRAM_NOTIFICATIONS_ENABLED=True, TELEGRAM_BOT_TOKEN and TELEGRAM_WEBHOOK_SECRET in .env."
    }

    Write-Host "Local preview is running: $publicUrl"
    Write-Host "Django log: $webLog"
    Write-Host "Worker log: $workerLog"
    Write-Host "Press Ctrl+C to stop the web server, worker and tunnel."
    Wait-Process -Id $tunnel.Id
} finally {
    if (Test-Path -LiteralPath $PidFile) {
        & $StopScript
    }
}
