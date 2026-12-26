@echo off
setlocal enabledelayedexpansion
title Twiggy Genie Launcher

echo ========================================================
echo   Twiggy Genie - Portable One-Click Launcher (Windows)
echo ========================================================
echo.

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

REM 1. Find a working Python executable
set "PY_CMD="
where py >nul 2>&1 && set "PY_CMD=py"
if not defined PY_CMD (
  where python >nul 2>&1 && set "PY_CMD=python"
)
if not defined PY_CMD (
  echo [ERROR] Python 3.10+ not found. Install from https://www.python.org/downloads/
  pause
  exit /b 1
)

REM 2. Check Node/npm
where npm >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Node.js/npm not found. Install LTS from https://nodejs.org/
  pause
  exit /b 1
)

REM 3. Ensure backend .env exists
if not exist "%ROOT%\backend\.env" (
  copy "%ROOT%\backend\.env.example" "%ROOT%\backend\.env" >nul
  echo [INFO] Created backend\.env from .env.example
  echo        (Optional: add your GEMINI_API_KEY in backend\.env for live Gemini chat!)
)

REM 4. Create backend virtualenv & install deps if missing
if not exist "%ROOT%\backend\.venv\Scripts\python.exe" (
  echo [INFO] Creating Python virtual environment...
  %PY_CMD% -m venv "%ROOT%\backend\.venv"
  echo [INFO] Installing backend dependencies...
  "%ROOT%\backend\.venv\Scripts\python.exe" -m pip install -r "%ROOT%\backend\requirements.txt"
)

REM 5. Install frontend deps if missing
if not exist "%ROOT%\frontend\node_modules" (
  echo [INFO] Installing frontend dependencies...
  pushd "%ROOT%\frontend"
  call npm install
  popd
)

REM 6. Start Backend (FastAPI + MCP at :8000) and Frontend (Vite at :5173)
REM Use /D so paths with spaces (e.g. "Vyshu Doll") always work reliably on any laptop.
echo [INFO] Starting Twiggy Genie Backend on http://127.0.0.1:8000 (MCP at /mcp) ...
start "Twiggy Genie Backend" /D "%ROOT%\backend" cmd /k ".venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"

timeout /t 3 /nobreak >nul

echo [INFO] Starting Twiggy Genie Frontend on http://localhost:5173 ...
start "Twiggy Genie Frontend" /D "%ROOT%\frontend" cmd /k "npm run dev"

timeout /t 3 /nobreak >nul

echo.
echo [READY] Opening http://localhost:5173 in your browser...
echo         Demo:     press "Try the demo" on the login page
echo         API docs:   http://127.0.0.1:8000/docs
echo         MCP URL:    http://127.0.0.1:8000/mcp
echo.
start "" "http://localhost:5173"
