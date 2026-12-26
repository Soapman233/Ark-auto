@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
echo AlphaArk 0.3.0 / 0.3.2   Offline only
echo 正在对比同一批 8 个四席开局，不连接模拟器或游戏。
".runtime\ark-full\ArkHarness\runtime\python.exe" -B -X utf8 tools\alpha_coop_eval.py --games 8 --seed 542602000 --jobs 3
set "ARK_RESULT=%ERRORLEVEL%"
if not "%ARK_RESULT%"=="0" echo Offline check failed. See the error above.
if /i not "%~1"=="--no-pause" pause
exit /b %ARK_RESULT%
