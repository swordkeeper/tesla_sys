@echo off
setlocal
title tesla_sys - Download market data
cd /d "%~dp0"

rem 从通达信 TQ 下载行情到本地库（历史 + 增量，盘中自动标记未完成）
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
"%PY%" -m app.tasks.download %*
popd

echo.
pause
