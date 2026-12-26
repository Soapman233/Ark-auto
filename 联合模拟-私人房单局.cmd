@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 仅用于已手动加入的私人房。启动后会就绪并操作本席，房主可能启动对局。
echo 请先与队友确认。需要停止时双击「停止实机操作」。
".runtime\vision-env\Scripts\python.exe" -u -X utf8 tools\ladder.py --private-room
pause
