# Full dependency ping: laptop stack, env paths, handoff wiring, VPS plane.
param(
    [string]$SshHost = "racknerd",
    [switch]$SkipOllamaLive
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = (Get-Command python).Source
Set-Location $Root

Write-Host "`n=== clip-farm ping-all ===`n" -ForegroundColor Cyan

Write-Host "--- docker compose ---"
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
docker compose ps --format "table {{.Name}}\t{{.Status}}" 2>&1
$ErrorActionPreference = $prevEap

$pidFile = Join-Path $Root ".agent\cook-worker.pid"
if (Test-Path $pidFile) {
    $pidText = (Get-Content -Raw $pidFile).Trim()
    if ($pidText -match '^\d+$' -and (Get-Process -Id ([int]$pidText) -ErrorAction SilentlyContinue)) {
        Write-Host "PONG  cook worker process (pid $pidText)"
    } elseif ($pidText -match '^\d+$') {
        Write-Host "FAIL  cook worker pid $pidText not running"
    }
}

Write-Host "`n--- python dependency matrix ---"
& $Python (Join-Path $PSScriptRoot "ping_dependencies.py")
$pyExit = $LASTEXITCODE

Write-Host "`n--- probe-studio (till, qwen, vps) ---"
$probeScript = Join-Path $PSScriptRoot "probe-studio.ps1"
if ($SkipOllamaLive) {
    & $probeScript -SkipEnsureEnv -SshHost $SshHost -SkipOllamaLive
} else {
    & $probeScript -SkipEnsureEnv -SshHost $SshHost
}
$probeExit = $LASTEXITCODE

if ($pyExit -ne 0 -or $probeExit -ne 0) {
    Write-Host "`nping-all: FAIL" -ForegroundColor Red
    exit 1
}
Write-Host "`nping-all: all PONG" -ForegroundColor Green
exit 0