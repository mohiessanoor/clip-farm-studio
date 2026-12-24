# Laptop + VPS health for automation (watchdog, CI, Task Scheduler).
# Uses piped bash for remote checks — not PowerShell here-strings on ssh.
param(
    [string]$SshHost = "racknerd",
    [string]$TillUrl = "http://127.0.0.1:8000/health",
    [switch]$SkipVps,
    [switch]$SkipOllamaLive,
    [switch]$SkipEnsureEnv
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$RemoteScript = Join-Path $Root "ops\racknerd\health-remote.sh"
$QwenProbe = Join-Path $PSScriptRoot "probe_local_qwen.py"
$Python = (Get-Command python).Source
$LogDir = Join-Path $Root ".agent"
$failures = [System.Collections.Generic.List[string]]::new()

function Add-Failure([string]$Message) {
    $failures.Add($Message)
    Write-Host "FAIL: $Message" -ForegroundColor Red
}

function Test-HttpOk([string]$Uri) {
    try {
        $r = Invoke-WebRequest -Uri $Uri -UseBasicParsing -TimeoutSec 5
        return $r.StatusCode -eq 200
    } catch {
        return $false
    }
}

function Get-UnixScriptText([string]$Path) {
    $bytes = [System.IO.File]::ReadAllBytes($Path)
    if ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF) {
        $bytes = $bytes[3..($bytes.Length - 1)]
    }
    $text = [System.Text.Encoding]::UTF8.GetString($bytes)
    if ($text.Length -gt 0 -and [int][char]$text[0] -eq 0xFEFF) {
        $text = $text.Substring(1)
    }
    return ($text -replace "`r`n", "`n" -replace "`r", "`n")
}

function Invoke-SshBashScript {
    param(
        [Parameter(Mandatory)]
        [string]$HostName,
        [Parameter(Mandatory)]
        [string]$ScriptText,
        [int]$TimeoutSec = 120
    )
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = "ssh"
    $psi.Arguments = "-o BatchMode=yes -o ConnectTimeout=20 $HostName bash --noprofile --norc -s"
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $proc = [System.Diagnostics.Process]::Start($psi)
    $utf8 = New-Object System.Text.UTF8Encoding $false
    $bytes = $utf8.GetBytes($ScriptText)
    $stdin = $proc.StandardInput.BaseStream
    $stdin.Write($bytes, 0, $bytes.Length)
    $stdin.Flush()
    $proc.StandardInput.Close()
    if (-not $proc.WaitForExit($TimeoutSec * 1000)) {
        $proc.Kill()
        throw "ssh bash -s timed out after ${TimeoutSec}s"
    }
    $out = $proc.StandardOutput.ReadToEnd()
    $err = $proc.StandardError.ReadToEnd()
    if ($out) { Write-Host $out.TrimEnd() }
    if ($proc.ExitCode -ne 0 -and $err) {
        Write-Host $err.TrimEnd() -ForegroundColor DarkYellow
    }
    return $proc.ExitCode
}

Set-Location $Root
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

if (-not $SkipEnsureEnv) {
    $envPath = Join-Path $Root ".env"
    if (-not (Test-Path $envPath)) {
        Add-Failure ".env is missing at repo root"
    } else {
        if (-not (Select-String -Path $envPath -Pattern '^LOCAL_QWEN_BASE_URL=' -Quiet)) {
            Add-Content -Path $envPath -Value "LOCAL_QWEN_BASE_URL=http://127.0.0.1:11434"
            Write-Host "added LOCAL_QWEN_BASE_URL to .env"
        }
        if (-not (Select-String -Path $envPath -Pattern '^LOCAL_QWEN_MODEL=' -Quiet)) {
            Add-Content -Path $envPath -Value "LOCAL_QWEN_MODEL=qwen2.5:latest"
            Write-Host "added LOCAL_QWEN_MODEL to .env"
        }
    }
}

Write-Host "=== laptop till ==="
if (Test-HttpOk $TillUrl) {
    Write-Host "till: OK $TillUrl"
} else {
    Add-Failure "laptop till not healthy at $TillUrl"
}

Write-Host "=== local qwen ==="
if ($SkipOllamaLive) {
    & $Python -c "from config import env as e; e.load_env(); from local_qwen import default_client; print('model', default_client()._model)"
    if ($LASTEXITCODE -ne 0) { Add-Failure "LOCAL_QWEN config load failed" }
} else {
    & $Python $QwenProbe
    if ($LASTEXITCODE -ne 0) { Add-Failure "LOCAL_QWEN live probe failed (is Ollama running?)" }
}

if (-not $SkipVps) {
    Write-Host "=== vps ($SshHost) ==="
    if (-not (Test-Path $RemoteScript)) {
        Add-Failure "missing $RemoteScript"
    } else {
        $scriptText = Get-UnixScriptText $RemoteScript
        $sshExit = Invoke-SshBashScript -HostName $SshHost -ScriptText $scriptText
        if ($sshExit -ne 0) {
            Add-Failure "VPS health-remote.sh exited $sshExit (SSH/auth or remote check)"
        }
    }
}

if ($failures.Count -gt 0) {
    Write-Host "probe-studio: $($failures.Count) failure(s)" -ForegroundColor Red
    exit 1
}

Write-Host "probe-studio: all checks passed"
exit 0