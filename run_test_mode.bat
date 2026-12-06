@echo off
cd /d "%~dp0"

set "PYTHON=C:\Users\13410\.conda\envs\work_health\python.exe"

echo ========================================================
echo   Work Health v3.0 - TEST MODE
echo   Config: 45s work / 30s 3-step voice stretch
echo   Python: %PYTHON%
echo ========================================================

if not exist "%PYTHON%" (
    echo [ERROR] work_health conda env not found: %PYTHON%
    pause
    exit /b 1
)

"%PYTHON%" src\main.py --test
if errorlevel 1 (
    echo.
    echo [ERROR] Application exited with code %errorlevel%
    echo Check app.log for details.
    pause
)
