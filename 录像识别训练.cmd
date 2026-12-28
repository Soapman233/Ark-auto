@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
if exist ".runtime\vision-env\Scripts\python.exe" (
  ".runtime\vision-env\Scripts\python.exe" -E -s -B -X utf8 "tools\ark_video_window.py" %*
) else (
  py -3.14 -E -s -B -X utf8 "tools\ark_video_window.py" %*
)
set "result=%errorlevel%"
if not "%result%"=="0" if /i not "%~1"=="--smoke" pause
exit /b %result%
