$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$env:PATH = "C:\Program Files\Docker\Docker\resources\bin;" + $env:PATH

Write-Host "=== Project Sentinel Demo Launcher ===" -ForegroundColor Cyan

if (-not (Test-Path (Join-Path $RepoRoot ".env"))) {
    Copy-Item (Join-Path $RepoRoot ".env.example") (Join-Path $RepoRoot ".env")
    Write-Host "[1/4] Created .env from .env.example (add GEMINI_API_KEY / ADAPTION_API_KEY if needed)." -ForegroundColor Yellow
}

Write-Host "[2/4] Starting 4-service target-stack via Docker Compose..." -ForegroundColor Green
Push-Location (Join-Path $RepoRoot "target-stack")
docker compose up -d --build
Pop-Location

Write-Host "[3/4] Starting FastAPI Control Plane on http://127.0.0.1:8080 ..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$RepoRoot'; `$env:PATH = 'C:\Program Files\Docker\Docker\resources\bin;' + `$env:PATH; uvicorn control-plane.main:app --host 127.0.0.1 --port 8080"

Write-Host "[4/4] Starting React Dashboard on http://localhost:5173 ..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$RepoRoot\dashboard'; npm run dev -- --port 5173"

Write-Host "`nDemo ready! Open http://localhost:5173 in your browser." -ForegroundColor Cyan
