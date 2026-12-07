@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
    echo Python 3.11+ belum ditemukan. Instal Python dulu lalu centang "Add python.exe to PATH".
    pause
    exit /b 1
)
py installer\setup_sirasa.py %*
if errorlevel 1 pause
