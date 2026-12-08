@echo off
chcp 65001 >nul
powershell -NoProfile -Command "Unregister-ScheduledTask -TaskName 'apt-watcher-daily' -Confirm:$false"
echo 자동 실행 작업을 삭제했습니다.
pause
