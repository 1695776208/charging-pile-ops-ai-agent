param(
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$LogDir = Join-Path $Root "logs"
$PidFile = Join-Path $Root ".run_pids.json"

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Charging Pile O&M AI Agent Platform - One-Click Launcher" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

# 1. Ensure .env exists
$EnvFile = Join-Path $Root ".env"
$EnvExample = Join-Path $Root ".env.example"
if (-not (Test-Path $EnvFile) -and (Test-Path $EnvExample)) {
    Copy-Item $EnvExample $EnvFile
    Write-Host "[INFO] Created .env from .env.example" -ForegroundColor Yellow
}

# 2. Check runtimes
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Host "[ERROR] Python 3.11+ not found in PATH." -ForegroundColor Red
    exit 1
}
if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    Write-Host "[ERROR] Node.js / npm not found in PATH." -ForegroundColor Red
    exit 1
}

# 3. Stop any previous run started by this launcher
if (Test-Path $PidFile) {
    Write-Host "[INFO] Cleaning up previous service processes..." -ForegroundColor Yellow
    & (Join-Path $Root "stop.ps1") -Quiet
}

# 4. Ensure frontend node_modules installed
$AdminDir = Join-Path $Root "frontend\admin-web"
$H5Dir = Join-Path $Root "frontend\staff-h5"
if (-not (Test-Path (Join-Path $AdminDir "node_modules"))) {
    Write-Host "[INFO] Installing admin-web dependencies (first run)..." -ForegroundColor Yellow
    Push-Location $AdminDir
    npm.cmd install --no-audit --no-fund
    Pop-Location
}
if (-not (Test-Path (Join-Path $H5Dir "node_modules"))) {
    Write-Host "[INFO] Installing staff-h5 dependencies (first run)..." -ForegroundColor Yellow
    Push-Location $H5Dir
    npm.cmd install --no-audit --no-fund
    Pop-Location
}

# 5. Start FastAPI Backend (port 8000)
$BackendDir = Join-Path $Root "backend"
$env:PYTHONPATH = $BackendDir
$BackendOut = Join-Path $LogDir "backend.out.log"
$BackendErr = Join-Path $LogDir "backend.err.log"
Write-Host "[1/3] Starting FastAPI Backend (http://127.0.0.1:18000)..." -ForegroundColor Green
$BackendProc = Start-Process -FilePath "python" `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "18000" `
    -WorkingDirectory $BackendDir `
    -RedirectStandardOutput $BackendOut `
    -RedirectStandardError $BackendErr `
    -WindowStyle Hidden -PassThru

# 6. Start Admin Web (port 15173)
$AdminOut = Join-Path $LogDir "admin-web.out.log"
$AdminErr = Join-Path $LogDir "admin-web.err.log"
Write-Host "[2/3] Starting Admin Web Console (http://localhost:15173)..." -ForegroundColor Green
$AdminProc = Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev", "--", "--host", "0.0.0.0", "--port", "15173" `
    -WorkingDirectory $AdminDir `
    -RedirectStandardOutput $AdminOut `
    -RedirectStandardError $AdminErr `
    -WindowStyle Hidden -PassThru

# 7. Start Staff H5 (port 15174)
$H5Out = Join-Path $LogDir "staff-h5.out.log"
$H5Err = Join-Path $LogDir "staff-h5.err.log"
Write-Host "[3/3] Starting Staff H5 Mobile App (http://localhost:15174)..." -ForegroundColor Green
$H5Proc = Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev", "--", "--host", "0.0.0.0", "--port", "15174" `
    -WorkingDirectory $H5Dir `
    -RedirectStandardOutput $H5Out `
    -RedirectStandardError $H5Err `
    -WindowStyle Hidden -PassThru

# Save PIDs for clean stop
@{
    backend_pid = $BackendProc.Id
    admin_pid   = $AdminProc.Id
    h5_pid      = $H5Proc.Id
    started_at  = (Get-Date).ToString("o")
} | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

# 8. Wait for Backend & Admin Web health checks
Write-Host "[WAIT] Waiting for services to become ready..." -ForegroundColor Yellow
$Ready = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:18000/health" -TimeoutSec 2
        if ($health.status -eq "ok") {
            $Ready = $true
            break
        }
    } catch { }
}

if (-not $Ready) {
    Write-Host "[WARN] Backend did not respond within 30s. Check logs\backend.err.log" -ForegroundColor Red
    exit 1
}

# Brief wait for Vite dev server
for ($i = 0; $i -lt 15; $i++) {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:15173" -UseBasicParsing -TimeoutSec 2
        if ($r.StatusCode -eq 200) { break }
    } catch {
        Start-Sleep -Seconds 1
    }
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Green
Write-Host "  ALL SERVICES STARTED SUCCESSFULLY!" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
Write-Host "  Admin Web Console : http://localhost:15173"
Write-Host "  Staff H5 Mobile   : http://localhost:15174"
Write-Host "  Backend API Docs  : http://127.0.0.1:18000/docs"
Write-Host "  Health & Metrics  : http://127.0.0.1:18000/health  |  /metrics"
Write-Host "  Demo Accounts     : admin (Admin Web) / staff01..staff12 (Staff H5) | Pwd: Admin@123"
Write-Host "  Logs Directory    : $LogDir"
Write-Host "  Stop All Services : Run stop.ps1 or double-click One-Click Stop"
Write-Host "============================================================" -ForegroundColor Green

if (-not $NoBrowser) {
    Start-Process "http://localhost:15173"
}
