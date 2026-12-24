# Pipe tailscale-postgres.sh to RackNerd with UTF-8 LF stdin (safe on Windows).
param([string]$SshHost = "racknerd")

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$ScriptPath = Join-Path $Root "ops\racknerd\tailscale-postgres.sh"
if (-not (Test-Path $ScriptPath)) { throw "Missing $ScriptPath" }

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

$text = Get-UnixScriptText $ScriptPath
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = "ssh"
$psi.Arguments = "-o BatchMode=yes -o ConnectTimeout=20 $SshHost sudo bash --noprofile --norc -s"
$psi.RedirectStandardInput = $true
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$psi.UseShellExecute = $false
$psi.CreateNoWindow = $true
$proc = [System.Diagnostics.Process]::Start($psi)
$utf8 = New-Object System.Text.UTF8Encoding $false
$bytes = $utf8.GetBytes($text)
$stdin = $proc.StandardInput.BaseStream
$stdin.Write($bytes, 0, $bytes.Length)
$stdin.Flush()
$proc.StandardInput.Close()
if (-not $proc.WaitForExit(120000)) {
    $proc.Kill()
    throw "apply-tailscale-postgres timed out"
}
$out = $proc.StandardOutput.ReadToEnd()
$err = $proc.StandardError.ReadToEnd()
if ($out) { Write-Host $out.TrimEnd() }
if ($proc.ExitCode -ne 0) {
    if ($err) { Write-Host $err.TrimEnd() -ForegroundColor Red }
    exit $proc.ExitCode
}
if ($err) { Write-Host $err.TrimEnd() -ForegroundColor DarkYellow }
Write-Host "apply-tailscale-postgres: OK"
exit 0