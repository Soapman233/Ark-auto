@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
".runtime\ark-full\ArkHarness\runtime\python.exe" -B -X utf8 tools\ark_joint_progress.py --with-decision
set "result=%errorlevel%"
if /i not "%~1"=="--no-pause" pause
exit /b %result%
