@echo off
chcp 65001 >nul
title Charging Pile Ops AI Agent - Reset Demo Data
echo [1/3] 正在停止当前服务...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop.ps1"
timeout /t 1 /nobreak >nul
echo [2/3] 正在清空本地演示数据库（恢复 3 条预警与初始工单/故障/请假）...
del /f /q "%~dp0backend\data\charging_ops.db" 2>nul
del /f /q "%~dp0backend\data\charging_ops.db-wal" 2>nul
del /f /q "%~dp0backend\data\charging_ops.db-shm" 2>nul
echo [3/3] 正在重新拉起全新演示环境...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
if errorlevel 1 (
    echo.
    echo [ERROR] 重置启动异常，请检查 logs\*.log
    pause
)
