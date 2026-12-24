# Logon task: forward laptop 55433 -> RackNerd Postgres (127.0.0.1:5432).
# Use when direct Tailscale TCP to 100.x:5432 fails on Windows (WinError 10013).
$ErrorActionPreference = "Stop"
$SshHost = "racknerd"
$LocalPort = 55433
$TaskName = "ClipFarmStudioPostgresTunnel"
$LogDir = Join-Path (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path ".agent"
$LogFile = Join-Path $LogDir "postgres-tunnel.log"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

$ssh = (Get-Command ssh).Source
$argList = "-N -o ServerAliveInterval=30 -o ExitOnForwardFailure=yes " +
    "-L 127.0.0.1:${LocalPort}:127.0.0.1:5432 $SshHost"
$action = New-ScheduledTaskAction -Execute $ssh -Argument $argList
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Host "Registered: $TaskName"
Write-Host "CLIP_FARM_VPS_DATABASE_URL host should be 127.0.0.1 port $LocalPort (not 5433 — local Postgres may use that)."
Write-Host "Start now: ssh -N -o ServerAliveInterval=30 -L 127.0.0.1:${LocalPort}:127.0.0.1:5432 $SshHost"
Write-Host "Log optional; tunnel is silent. Test: python ops/desktop/ping_dependencies.py (postgres vps line)"