@echo off
chcp 65001 >nul
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\SIDRenderMonitor.vbs" 2>nul
echo 자동 실행을 해제했습니다. 지금 실행 중인 에이전트는 작업 관리자에서 pythonw.exe 를 종료하거나 PC를 재시작하세요.
pause
