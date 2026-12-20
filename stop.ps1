param(
    [switch]$Quiet
)

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidFile = Join-Path $Root ".run_pids.json"

function Kill-Tree([int]$TargetPid) {
    if ($TargetPid -gt 0) {
        try {
            & taskkill /F /T /PID $TargetPid 2>$null | Out-Null
        } catch { }
    }
}

if (Test-Path $PidFile) {
    try {
        $pids = Get-Content $PidFile -Raw | ConvertFrom-Json
        Kill-Tree ([int]$pids.backend_pid)
        Kill-Tree ([int]$pids.admin_pid)
        Kill-Tree ([int]$pids.h5_pid)
    } catch { }
    Remove-Item -Force -ErrorAction SilentlyContinue $PidFile
}

# Also clean up any remaining processes listening on 18000 / 15173 / 15174
foreach ($port in @(18000, 15173, 15174)) {
    try {
        $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
        foreach ($c in $conns) {
            Kill-Tree ([int]$c.OwningProcess)
        }
    } catch { }
}

if (-not $Quiet) {
    Write-Host "[OK] All Charging Pile O&M AI Agent services (ports 18000/15173/15174) have been stopped." -ForegroundColor Green
}
