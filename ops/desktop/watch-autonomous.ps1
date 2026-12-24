# Lightweight watchdog: till healthy, cook worker alive, pending tickets on the rail.
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$StartScript = Join-Path $PSScriptRoot "start-autonomous.ps1"
$Till = "http://127.0.0.1:8000/health"
$LogDir = Join-Path $Root ".agent"
$WorkerPidFile = Join-Path $LogDir "cook-worker.pid"
$Python = (Get-Command python).Source

function Test-TillUp {
    try {
        return (Invoke-WebRequest -Uri $Till -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200
    } catch {
        return $false
    }
}

function Test-CookAlive {
    if (-not (Test-Path $WorkerPidFile)) { return $false }
    $pidText = (Get-Content -Raw $WorkerPidFile).Trim()
    if ($pidText -notmatch '^\d+$') { return $false }
    return $null -ne (Get-Process -Id ([int]$pidText) -ErrorAction SilentlyContinue)
}

$needsStart = $false
if (-not (Test-TillUp)) { $needsStart = $true }
if (-not (Test-CookAlive)) { $needsStart = $true }

Set-Location $Root
if (-not $needsStart) {
    & $Python (Join-Path $PSScriptRoot "reconcile_rail.py") | Out-Null
    # Catch-up if the worker's own handoff missed (VPS down, remote unset).
    # Logging goes to stderr; do not let it trip $ErrorActionPreference = "Stop".
    $ErrorActionPreference = "Continue"
    & $Python -m handoff once *>> (Join-Path $LogDir "handoff.log")
    exit 0
}

# Run full start in a hidden host so docker compose progress does not flash a console.
Start-Process -FilePath "powershell.exe" `
    -ArgumentList @(
        "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass",
        "-File", $StartScript
    ) `
    -WorkingDirectory $Root `
    -WindowStyle Hidden