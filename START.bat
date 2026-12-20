@echo off
REM LOCUS - Local Startup Script for Windows

echo.
echo ================================================================================
echo    LOCUS - Spatial Commercial Intelligence for Chennai
echo ================================================================================
echo.

set "PROJECT_DIR=%~dp0"
set "VENV=%PROJECT_DIR%.venv\Scripts\python.exe"

if not exist "%VENV%" (
  echo [ERROR] Virtual environment not found at "%VENV%".
  echo Create it first: python -m venv .venv ^&^& .venv\Scripts\pip install -r requirements-dev.txt
  exit /b 1
)

echo [1/3] Starting Backend API (port 8000)...
start "LOCUS API" /D "%PROJECT_DIR%api" "%VENV%" -m uvicorn index:app --host 127.0.0.1 --port 8000
timeout /t 2 /nobreak >nul

echo [2/3] Starting Frontend Server (port 8080)...
start "LOCUS Web" /D "%PROJECT_DIR%frontend" "%VENV%" -m http.server 8080
timeout /t 2 /nobreak >nul

echo [3/3] Opening Browser...
start "" http://127.0.0.1:8080/index.html

echo.
echo ================================================================================
echo Services started:
echo   Web App:   http://127.0.0.1:8080/index.html
echo   Workbench: http://127.0.0.1:8080/app.html
echo   API Docs:  http://127.0.0.1:8000/docs
echo   Health:    http://127.0.0.1:8000/health
echo.
echo Close the two server windows to stop LOCUS.
echo ================================================================================
echo.
