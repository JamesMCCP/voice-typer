@echo off
REM One-time setup for voice-typer: creates a local virtual environment and installs deps.
REM Run this once after downloading. Requires Python 3.11+ installed and on your PATH.
cd /d "%~dp0"

echo Creating virtual environment (.venv)...
python -m venv .venv
if errorlevel 1 (
    echo.
    echo Could not create the virtual environment.
    echo Make sure Python 3.11+ is installed and on your PATH ^(python.org^).
    pause
    exit /b 1
)

echo Installing dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo Dependency install failed. See the messages above.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo  Setup complete.
echo.
echo  Next:
echo   1. Get a Gladia API key at https://app.gladia.io  ^(free tier^).
echo   2. Set GLADIA_API_KEY in your environment, OR just paste
echo      the key into the bar the first time it asks.
echo   3. Launch it:
echo        voice-typer.vbs    ^(silent, no console^)
echo        start-debug.bat    ^(with a console, for troubleshooting^)
echo ============================================================
pause
