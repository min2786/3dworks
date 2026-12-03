@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/3] 필요한 파이썬 패키지 설치...
python -m pip install -r requirements.txt
set "VBS=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\SIDRenderMonitor.vbs"
echo [2/3] 윈도우 시작 시 자동 실행 등록...
(
echo Set sh = CreateObject^("WScript.Shell"^)
echo sh.CurrentDirectory = "%~dp0"
echo sh.Run "pythonw ""%~dp0agent.py""", 0, False
) > "%VBS%"
echo [3/3] 에이전트를 백그라운드로 시작...
start "" wscript "%VBS%"
echo.
echo 완료! 에이전트가 백그라운드에서 실행 중입니다.
echo 기록: %~dp0data\agent.log
pause
