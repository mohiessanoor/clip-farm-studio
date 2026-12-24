# Laptop autonomous stack: Docker till + book + queue; host GPU cook (not the Compose worker).
param([switch]$VerboseLog)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = (Get-Command python).Source
$LogDir = Join-Path $Root ".agent"
$WorkerLog = Join-Path $LogDir "cook-worker.log"
$WorkerPidFile = Join-Path $LogDir "cook-worker.pid"
$StartLog = Join-Path $LogDir "start-autonomous.log"
$Till = "http://127.0.0.1:8000/health"

function Write-StartLog([string]$Message) {
    $line = "{0:o} {1}" -f (Get-Date), $Message
    Add-Content -Path $StartLog -Value $line -Encoding utf8
    if ($VerboseLog) { Write-Host $Message }
}

function Test-TillUp {
    try {
        return (Invoke-WebRequest -Uri $Till -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200
    } catch {
        return $false
    }
}

function Stop-CookWorker {
    if (Test-Path $WorkerPidFile) {
        $pidText = (Get-Content -Raw $WorkerPidFile).Trim()
        if ($pidText -match '^\d+$') {
            Stop-Process -Id ([int]$pidText) -Force -ErrorAction SilentlyContinue
        }
        Remove-Item $WorkerPidFile -Force -ErrorAction SilentlyContinue
    }
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match '-m rail(\s|$)' -and $_.CommandLine -match [regex]::Escape($Root) } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

Set-Location $Root
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

$cfg = $env:CLIP_FARM_CONFIG_DIR
if (-not $cfg) { $cfg = "C:\Users\essan\clip-farm-config" }
if (-not (Select-String -Path .env -Pattern "^YOUTUBE_REFRESH_TOKEN=" -Quiet -ErrorAction SilentlyContinue)) {
    $rtPath = Join-Path $cfg "youtube-refresh-token"
    if (Test-Path $rtPath) {
        $rt = (Get-Content -Raw $rtPath).Trim()
        Add-Content .env "YOUTUBE_REFRESH_TOKEN=$rt"
    }
}
if (-not (Select-String -Path .env -Pattern "^YOUTUBE_CLIENT_FILE=" -Quiet -ErrorAction SilentlyContinue)) {
    Add-Content .env "YOUTUBE_CLIENT_FILE=$(Join-Path $cfg 'youtube-client.json')"
}

# Clip Farm queue must be Compose Redis on 127.0.0.1:6379. WSL redis-server steals that port.
$ErrorActionPreference = "Continue"
wsl -d Ubuntu-24.04 -- bash -lc "sudo service redis-server stop 2>/dev/null || sudo systemctl stop redis-server 2>/dev/null || true" 2>$null | Out-Null
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$env:COMPOSE_ANSI = "never"
docker compose up -d --quiet-pull postgres redis door *>> $StartLog
docker compose stop worker *>> $StartLog
$ErrorActionPreference = $prevEap
Write-StartLog "compose up postgres redis door"

$deadline = (Get-Date).AddMinutes(3)
do {
    Start-Sleep -Seconds 3
    $up = Test-TillUp
} while (-not $up -and (Get-Date) -lt $deadline)
if (-not $up) { throw "Till did not become healthy on port 8000" }

# No cook is running yet: any PROCESSING row is orphaned (e.g. dead Compose worker).
$orphanOut = & $Python -c @"
from config import env as envfile
import os
import psycopg
from psycopg.rows import dict_row
from domain.job import JobStatus, job_abandoned
from ledger import fetch_job, save_abandoned_job
from rail.events import announce
envfile.load_env()
url = os.environ['DATABASE_URL']
redis = os.environ.get('REDIS_URL', '') or None
failed = []
with psycopg.connect(url, row_factory=dict_row) as conn:
    rows = conn.execute(
        'SELECT id FROM jobs WHERE status = %s ORDER BY updated_at',
        (JobStatus.PROCESSING.value,),
    ).fetchall()
    for row in rows:
        job = fetch_job(conn, row['id'])
        if job is None or job.status is not JobStatus.PROCESSING:
            continue
        abandoned = job_abandoned(job)
        if save_abandoned_job(conn, abandoned, 0.0):
            failed.append(abandoned)
for job in failed:
    announce(job, redis)
print('recovered_orphans', len(failed))
"@ 2>&1
Write-StartLog ($orphanOut | Out-String).Trim()

Stop-CookWorker

& $Python (Join-Path $PSScriptRoot "reconcile_rail.py")
if ($LASTEXITCODE -ne 0) { throw "reconcile_rail.py failed (exit $LASTEXITCODE)" }

$env:WORKER_BURST = "false"
$env:PYTHONUNBUFFERED = "1"
$startArgs = @(
    "-u", "-m", "rail"
)
$proc = Start-Process -FilePath $Python -ArgumentList $startArgs `
    -WorkingDirectory $Root `
    -WindowStyle Hidden `
    -RedirectStandardOutput $WorkerLog `
    -RedirectStandardError (Join-Path $LogDir "cook-worker.err.log") `
    -PassThru
Set-Content -Path $WorkerPidFile -Value $proc.Id -NoNewline
Write-StartLog "clip-farm autonomous: till=8000 cook_pid=$($proc.Id) worker_log=$WorkerLog"