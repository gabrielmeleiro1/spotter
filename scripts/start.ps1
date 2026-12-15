# Start Spotter on Windows:
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1
# Starts Ollama if it is installed and not running, then serves the app on http://localhost:8000.
# Browsers allow the microphone on localhost, so Voice works in a browser on this computer. Stop with Ctrl+C.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

$python = Join-Path $HOME ".venvs\spotter\Scripts\python.exe"
$ollama = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"

if (Test-Path $ollama) {
    try { Invoke-RestMethod http://localhost:11434/api/tags -TimeoutSec 2 | Out-Null }
    catch {
        Write-Host "Starting Ollama..."
        Start-Process -WindowStyle Hidden -FilePath $ollama -ArgumentList "serve"
        Start-Sleep -Seconds 2
    }
}

Write-Host ""
Write-Host "  Spotter: http://localhost:8000   (Ctrl+C to stop)" -ForegroundColor Green
Write-Host ""
& $python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
