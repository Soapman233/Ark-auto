@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "OPENBLAS_NUM_THREADS=1"
set "ARKPY=.runtime\ark-full\ArkHarness\runtime\python.exe"
"%ARKPY%" -B -X utf8 tools\index_tutorial_sources.py --check
if errorlevel 1 goto fail
"%ARKPY%" -B -X utf8 tools\ark_knowledge.py check
if errorlevel 1 goto fail
"%ARKPY%" -B -X utf8 tools\verify_tutorial_training.py
if errorlevel 1 goto fail
if /i not "%~1"=="--no-pause" pause
exit /b 0
:fail
echo Offline verification failed. See details above.
if /i not "%~1"=="--no-pause" pause
exit /b 1
