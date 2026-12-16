@echo off
setlocal enabledelayedexpansion
title tesla_sys - Stock Assistant System
cd /d "%~dp0"

rem ============================================================
rem  tesla_sys main entry. Double-click to start the whole app.
rem  One window = one application (API + built frontend at :8000)
rem ============================================================

rem ---- 1. locate Python (conda env "tesla") ----
set "PY="
for %%P in (
  "E:\anaconda3\envs\tesla\python.exe"
  "%USERPROFILE%\miniconda3\envs\tesla\python.exe"
  "%USERPROFILE%\anaconda3\envs\tesla\python.exe"
) do if not defined PY if exist %%~P set "PY=%%~P"

if not defined PY (
  echo.
  echo [ERROR] Python environment "tesla" was not found.
  echo         Expected at: E:\anaconda3\envs\tesla\python.exe
  echo         Create it with: conda create -n tesla python=3.11 pip -y
  echo.
  pause
  exit /b 1
)

rem ---- 2. make node available (needed only to rebuild frontend) ----
if exist "%ProgramFiles%\nodejs\node.exe" set "PATH=%ProgramFiles%\nodejs;%PATH%"
if exist "%USERPROFILE%\node-portable\node-v20.18.1-win-x64\node.exe" set "PATH=%USERPROFILE%\node-portable\node-v20.18.1-win-x64;%PATH%"
if exist "%USERPROFILE%\.trae-cn\sdks\versions\node\current\node.exe" set "PATH=%USERPROFILE%\.trae-cn\sdks\versions\node\current;%PATH%"

rem ---- 3. rebuild frontend so the page is always current ----
where node >nul 2>nul
if not errorlevel 1 (
  echo [1/2] Building frontend ...
  pushd frontend
  call npm run build
  set "BUILD_RC=!errorlevel!"
  popd
  if not "!BUILD_RC!"=="0" (
    if exist "frontend\dist\index.html" (
      echo [WARN] Frontend build failed, using existing dist.
    ) else (
      echo.
      echo [ERROR] Frontend build failed and no dist folder found.
      pause
      exit /b 1
    )
  )
) else (
  echo [WARN] node.exe not found, skipping frontend build.
)

if not exist "frontend\dist\index.html" (
  echo.
  echo [ERROR] frontend\dist is missing.
  echo         Install Node.js then run: cd frontend ^&^& npm install ^&^& npm run build
  echo.
  pause
  exit /b 1
)

rem ---- 4. start server, then open the browser ----
echo [2/2] Starting tesla_sys at http://127.0.0.1:8000
echo       Keep this window open. Close it to stop the application.
echo.
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 3; Start-Process 'http://127.0.0.1:8000'"

pushd backend
"%PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
popd

echo.
echo Server stopped.
pause
