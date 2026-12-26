@echo off
cd /d "%~dp0"
".runtime\vision-env\Scripts\python.exe" -X utf8 tools\ladder.py --unlock
pause
