@echo off
cd /d "%~dp0"
uv run pressure-regions %*
if errorlevel 1 (
    echo.
    echo The program did not start.
    echo From this folder, run:  uv sync
    echo then double-click run.bat again.
    pause
)
