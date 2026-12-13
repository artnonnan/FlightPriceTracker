@echo off
setlocal
cd /d "%~dp0"
title Flight Price Tracker - scrape %*
set PYTHONUTF8=1
set PYTHONUNBUFFERED=1
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo .venv not found: run "uv sync" first
  pause
  exit /b 1
)
echo === scrape %date% %time% ===
"%PY%" -m tracker scrape %*
set "RC=%errorlevel%"
echo.
echo === build dashboard data ===
"%PY%" -m tracker build
echo.
echo === finished %date% %time% (scrape exit code %RC%) ===
echo dashboard: "%PY%" -m http.server -d site 8000  then open http://localhost:8000
pause
exit /b %RC%
