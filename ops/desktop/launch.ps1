# Opens the Clip Farm Studio window. Starts the till on 127.0.0.1:8000 if it is down.
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = (Get-Command python).Source
$Pythonw = Join-Path (Split-Path $Python) "pythonw.exe"
$Till = "http://127.0.0.1:8000/health"

function Test-Till {
    try {
        $response = Invoke-WebRequest -Uri $Till -UseBasicParsing -TimeoutSec 2
        return $response.StatusCode -eq 200
    } catch {
        return $false
    }
}

Set-Location $Root

if (-not (Test-Till)) {
    Start-Process -FilePath $Python -ArgumentList @(
        "-m", "uvicorn", "door.main:app",
        "--host", "127.0.0.1",
        "--port", "8000"
    ) -WorkingDirectory $Root -WindowStyle Minimized

    $ready = $false
    foreach ($i in 1..40) {
        Start-Sleep -Milliseconds 500
        if (Test-Till) {
            $ready = $true
            break
        }
    }
    if (-not $ready) {
        throw "The till did not start on http://127.0.0.1:8000"
    }
}

$ui = $Pythonw
if (-not (Test-Path $ui)) {
    $ui = $Python
}

Start-Process -FilePath $ui -ArgumentList @("-m", "ui", "--port", "8000") -WorkingDirectory $Root -Wait
