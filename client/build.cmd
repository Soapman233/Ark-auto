@echo off
setlocal
cd /d "%~dp0.."
rem Local native build. For a redistributable zip run client\package.ps1.
dotnet publish client\shell\ArkAuto.csproj -c Release --no-self-contained -p:DebugType=None -p:DebugSymbols=false -o .runtime\native-client || exit /b 1
if not exist ".runtime\native-client\ArkAuto.exe" exit /b 1
exit /b 0
