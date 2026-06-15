@echo off
REM Launch voice-typer WITH a console so errors are visible (use this while testing).
REM For normal silent use, double-click voice-typer.vbs instead.
cd /d "%~dp0"
".venv\Scripts\python.exe" run.py
echo.
echo (voice-typer exited - press a key to close)
pause >nul
