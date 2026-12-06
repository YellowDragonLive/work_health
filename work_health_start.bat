@echo off
cd /d "%~dp0"

set "PYTHON=C:\Users\13410\.conda\envs\work_health\python.exe"

echo ========================================================
echo   Work Health v3.1 - Calibrated Sleep & Stretch
echo   Sleep : 20:30 Calm / 21:30 Mg / 22:00 Lock / 06:00 Wake
echo   Python: %PYTHON%
echo ========================================================

if not exist "%PYTHON%" (
    echo [ERROR] work_health conda env not found: %PYTHON%
    pause
    exit /b 1
)

"%PYTHON%" src\main.py
if errorlevel 1 (
    echo.
    echo [ERROR] Application exited with code %errorlevel%
    echo Check app.log for details.
    pause
)
