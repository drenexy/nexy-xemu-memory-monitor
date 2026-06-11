@echo off
setlocal
cd /d "%~dp0"

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1"

if errorlevel 1 (
    echo.
    echo Nexy Xemu Memory Monitor could not start.
    echo If Python is missing, install Python 3.10 or newer from:
    echo https://www.python.org/downloads/windows/
    echo.
    pause
)
