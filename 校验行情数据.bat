@echo off
setlocal
title tesla_sys - Verify market data
cd /d "%~dp0"

rem 校验本地行情库：完整性、价格合理性、双份冗余一致性、未完成标记
set "PY="
for %%P in (
  "E:\anaconda3\envs\tesla\python.exe"
  "%USERPROFILE%\miniconda3\envs\tesla\python.exe"
  "%USERPROFILE%\anaconda3\envs\tesla\python.exe"
) do if not defined PY if exist %%~P set "PY=%%~P"

if not defined PY (
  echo [ERROR] Python environment "tesla" was not found.
  pause
  exit /b 1
)

pushd backend
"%PY%" -m app.tasks.verify %*
popd

echo.
pause
