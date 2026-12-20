@echo off
chcp 65001 >nul
title Charging Pile Ops AI Agent - One-Click Stop
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop.ps1"
pause
