@echo off
chcp 65001 >nul
title Charging Pile Ops AI Agent - One-Click Start
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
if errorlevel 1 (
    echo.
    echo [ERROR] Startup encountered an issue. Check logs\*.log for details.
    pause
)
