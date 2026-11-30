# PowerShell launcher for Portfolio Sentinel on Windows
[CmdletBinding()]
param (
    [string]$Mode = "app"
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ScriptDir

# Check Python environment
$PythonExe = $null

if (Test-Path "$ScriptDir\.venv\Scripts\python.exe") {
    $PythonExe = "$ScriptDir\.venv\Scripts\python.exe"
} elseif (Test-Path "C:\Users\ADMIN\anaconda3\python.exe") {
    $PythonExe = "C:\Users\ADMIN\anaconda3\python.exe"
} else {
    $PythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($PythonCmd) {
        $PythonExe = $PythonCmd.Source
    }
}

if (-not $PythonExe) {
    Write-Host "[LỖI] Không tìm thấy Python thực thi. Vui lòng cài đặt Python hoặc tạo môi trường .venv." -ForegroundColor Red
    exit 1
}

Write-Host "Portfolio Sentinel - Sử dụng Python: $PythonExe" -ForegroundColor Cyan

if ($Mode -eq "collector") {
    Write-Host "Khởi chạy Market Data Collector..." -ForegroundColor Green
    & $PythonExe -m API.collector
} elseif ($Mode -eq "test") {
    Write-Host "Chạy bộ kiểm thử pytest..." -ForegroundColor Green
    & $PythonExe -m pytest backtest -v
} else {
    Write-Host "Khởi chạy SSI Collector nền và Giao diện Streamlit..." -ForegroundColor Green
    $LogDir = Join-Path $ScriptDir "outputs"
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    $CollectorLog = Join-Path $LogDir "collector.log"
    $CollectorErrorLog = Join-Path $LogDir "collector-error.log"
    $CollectorProcess = Start-Process -FilePath $PythonExe `
        -ArgumentList @("-m", "API.collector") `
        -WorkingDirectory $ScriptDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput $CollectorLog `
        -RedirectStandardError $CollectorErrorLog `
        -PassThru
    Write-Host "Collector PID $($CollectorProcess.Id). Nhật ký: $CollectorErrorLog" -ForegroundColor DarkGray
    try {
        & $PythonExe -m streamlit run app.py
    } finally {
        if ($CollectorProcess -and -not $CollectorProcess.HasExited) {
            Stop-Process -Id $CollectorProcess.Id
            $CollectorProcess.WaitForExit(5000)
        }
    }
}
