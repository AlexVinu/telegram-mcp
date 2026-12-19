@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  python scripts\install_codex.py
) else (
  py -3 scripts\install_codex.py
)
pause
