# Prove laptop -> VPS Postgres over Tailscale (no SSH tunnel).
param([string]$HostIp = "100.96.121.31", [int]$Port = 5432)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $Root

$tn = Test-NetConnection -ComputerName $HostIp -Port $Port -WarningAction SilentlyContinue
if (-not $tn.TcpTestSucceeded) {
    Write-Host "FAIL: TCP $HostIp`:$Port (Tailscale). See ops/racknerd/TAILSCALE.md troubleshooting." -ForegroundColor Red
    exit 1
}
Write-Host "PONG  TCP $HostIp`:$Port via $($tn.InterfaceAlias)"

& python -c "from config import env; env.load_env(); import os, psycopg; psycopg.connect(os.environ['CLIP_FARM_VPS_DATABASE_URL'], connect_timeout=12).execute('SELECT 1'); print('vps_db_OK')"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "test-tailscale-postgres: OK"
exit 0