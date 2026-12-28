@echo off
chcp 65001 >nul
cd /d "%~dp0"
set TMP=J:\dev\.cache\tmp
set TEMP=J:\dev\.cache\tmp
if not exist "%TMP%" mkdir "%TMP%" >nul 2>nul
start "" ".venv\Scripts\pythonw.exe" -m app.main