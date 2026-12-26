@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "NODE_BIN=.runtime\ark-full\ArkHarness\runtime\node.exe"
echo 重新计算同一个开局的两种结局。仅在本地模拟，不连接设备。
echo 第一组完成三笔倒转后交战，第二组继续积累资金并转阵。
"%NODE_BIN%" tools\probe-reverse-opening-verify.mjs 72b092cf6-band_prepfin-mode_single_10-stash10vhm/64113844.json --demo
if errorlevel 1 goto failed
"%NODE_BIN%" tools\probe-reverse-opening-verify.mjs 59b97c6a9-band_prepfin-mode_single_10-stash10vhm-fight59/64113844.json --demo
if errorlevel 1 goto failed
echo.
echo 这是挑选过的开局。客户端只复验了倒转阶段，实际对局不保证成型或通关。
if /i not "%~1"=="--no-pause" pause
exit /b 0
:failed
echo Offline replay did not match. See the error above.
if /i not "%~1"=="--no-pause" pause
exit /b 1
