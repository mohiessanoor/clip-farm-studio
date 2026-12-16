# Puts a Clip Farm Studio shortcut on this user's Desktop.
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Launch = Join-Path $PSScriptRoot "launch.ps1"
$Desktop = [Environment]::GetFolderPath("Desktop")
$LinkPath = Join-Path $Desktop "Clip Farm Studio.lnk"
$Pythonw = Join-Path (Split-Path (Get-Command python).Source) "pythonw.exe"

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($LinkPath)
$shortcut.TargetPath = "powershell.exe"
$shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Launch`""
$shortcut.WorkingDirectory = $Root
$shortcut.WindowStyle = 7
$shortcut.Description = "Clip Farm Studio"
if (Test-Path $Pythonw) {
    $shortcut.IconLocation = "$Pythonw,0"
}
$shortcut.Save()
Write-Output $LinkPath
