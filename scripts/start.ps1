# Start Spotter on this PC and share it to your phone over Tailscale (HTTPS, tailnet only).
#
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1
#
# Options:
#   -Port 8000          port for the app
#   -NoTailscale        only run locally (http://localhost:8000)
#   -Venv <path>        Python venv to use (default: $env:SPOTTER_VENV or ~\.venvs\spotter)
param(
    [int]$Port = 8000,
    [switch]$NoTailscale,
    [string]$Venv = $(if ($env:SPOTTER_VENV) { $env:SPOTTER_VENV } else { Join-Path $HOME ".venvs\spotter" })
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# 1. Python env (kept outside Google Drive so Drive doesn't sync thousands of files)
$python = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "No venv at $Venv. Create it with:" -ForegroundColor Yellow
    Write-Host "  uv venv --python 3.12 `"$Venv`"; uv pip install --python `"$python`" -r requirements.txt"
    exit 1
}

# 2. Local LLM (optional: without it Spotter uses the rules parser + template explanations)
$ollama = Get-Command ollama -ErrorAction SilentlyContinue
if (-not $ollama) {
    $guess = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
    if (Test-Path $guess) { $ollama = Get-Item $guess }
}
if ($ollama) {
    try { Invoke-RestMethod http://localhost:11434/api/tags -TimeoutSec 2 | Out-Null }
    catch {
        Write-Host "Starting Ollama..."
        Start-Process -WindowStyle Hidden -FilePath $ollama.Source -ArgumentList "serve"
        Start-Sleep -Seconds 2
    }
} else {
    Write-Host "Ollama not found: LLM features fall back to rules. Install from https://ollama.com" -ForegroundColor Yellow
}

# 3. Tailscale: HTTPS on https://<this-pc>.<tailnet>.ts.net -> localhost:$Port
$url = "http://localhost:$Port"
if (-not $NoTailscale) {
    $ts = "C:\Program Files\Tailscale\tailscale.exe"
    if (-not (Test-Path $ts)) { $ts = (Get-Command tailscale -ErrorAction SilentlyContinue).Source }
    if ($ts) {
        & $ts serve --bg --https=443 $Port | Out-Null
        if ($LASTEXITCODE -eq 0) {
            $dns = ((& $ts status --json | ConvertFrom-Json).Self.DNSName).TrimEnd(".")
            $url = "https://$dns"
        } else {
            Write-Host "tailscale serve failed. Enable HTTPS certificates in the Tailscale admin console (DNS page)." -ForegroundColor Yellow
        }
    } else {
        Write-Host "Tailscale not installed; running locally only." -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "  Spotter is starting." -ForegroundColor Green
Write-Host "  On this PC:   http://localhost:$Port"
if ($url -like "https://*") { Write-Host "  On your phone: $url   (phone must be signed in to Tailscale)" -ForegroundColor Cyan }
Write-Host "  Stop with Ctrl+C. Stop sharing with: tailscale serve --https=443 off"
Write-Host ""

& $python -m uvicorn backend.app.main:app --host 127.0.0.1 --port $Port
