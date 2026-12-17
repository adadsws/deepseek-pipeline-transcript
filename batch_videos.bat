@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
rem Run the project entry and keep startup errors visible when double-clicked.
pushd "%~dp0"
if errorlevel 1 (
    echo ERROR: cannot open the project directory.
    pause
    exit /b 2
)

set "PYTHONUTF8=1"
set "PYTHONPATH="

"%~dp0.venv\Scripts\python.exe" "%~dp0scripts\headless_batch.py" %*
set "exit_code=%ERRORLEVEL%"

echo.
if not "%exit_code%"=="0" (
    echo Batch stopped. Exit code: %exit_code%
    echo Press any key to close this window.
    pause >nul
)
popd
exit /b %exit_code%
