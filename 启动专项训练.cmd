@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
node --disable-warning=ExperimentalWarning tools\special.mjs start
if errorlevel 1 (
  pause
  exit /b 1
)
pause
exit /b 0
