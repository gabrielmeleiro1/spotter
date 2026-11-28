# Start Spotter on Windows and share it to your phone over Tailscale HTTPS.
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

$python = Join-Path $HOME ".venvs\spotter\Scripts\python.exe"
$ollama = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
$ts = "C:\Program Files\Tailscale\tailscale.exe"

# Start Ollama if installed and not already running
if (Test-Path $ollama) {
    try { Invoke-RestMethod http://localhost:11434/api/tags -TimeoutSec 2 | Out-Null }
    catch {
        Write-Host "Starting Ollama..."
        Start-Process -WindowStyle Hidden -FilePath $ollama -ArgumentList "serve"
        Start-Sleep -Seconds 2
    }
}

# Share over Tailscale HTTPS if installed
$url = "http://localhost:8000"
if (Test-Path $ts) {
    & $ts serve --bg --https=443 8000 | Out-Null
    $dns = ((& $ts status --json | ConvertFrom-Json).Self.DNSName).TrimEnd(".")
    $url = "https://$dns"
}

Write-Host ""
Write-Host "  Spotter: http://localhost:8000   phone: $url" -ForegroundColor Green
Write-Host "  Stop with Ctrl+C. Stop sharing: tailscale serve --https=443 off"
Write-Host ""

& $python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
