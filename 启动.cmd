@echo off
setlocal
cd /d "%~dp0"
if not exist ".runtime\engine\tools\versions\runtime.mjs" (
  python setup.py
  if errorlevel 1 goto fail
)
set PORT=8764
node server.mjs --open
if not errorlevel 1 exit /b
:fail
pause
