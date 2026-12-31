@echo off
setlocal
cd /d "%~dp0"
set "ARK_DESKTOP=dist\ArkAuto-Joint108-Alliance13-win-x64.exe"
if /i "%~1"=="--source" goto source
if not exist "%ARK_DESKTOP%" goto source
if /i "%~1"=="--path" goto show
start "" "%ARK_DESKTOP%"
exit /b %errorlevel%

:source
set "ARK_DESKTOP=.runtime\native-client\ArkAuto.exe"
if /i "%~1"=="--path" goto show
if not exist ".runtime\native-client\ArkAuto.exe" (
    call "client\build.cmd"
    if errorlevel 1 (
        pause
        exit /b 1
    )
)
start "" "%ARK_DESKTOP%"
exit /b %errorlevel%

:show
for %%I in ("%ARK_DESKTOP%") do echo "%%~fI"
exit /b 0
