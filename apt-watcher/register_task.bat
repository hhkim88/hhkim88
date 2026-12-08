@echo off
chcp 65001 >nul
cd /d "%~dp0"
set TIME_AT=09:00
if not "%~1"=="" set TIME_AT=%~1
echo 매일 %TIME_AT% 에 급매 점검 작업을 등록합니다...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$a = New-ScheduledTaskAction -Execute '%~dp0.venv\Scripts\pythonw.exe' -Argument '-m apt_watcher daily' -WorkingDirectory '%~dp0';" ^
  "$t = New-ScheduledTaskTrigger -Daily -At '%TIME_AT%';" ^
  "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 30);" ^
  "Register-ScheduledTask -TaskName 'apt-watcher-daily' -Action $a -Trigger $t -Settings $s -Force | Out-Null"
if errorlevel 1 (
  echo [오류] 등록 실패. 이 파일을 마우스 오른쪽 클릭 후 "관리자 권한으로 실행" 해보세요.
) else (
  echo [완료] 작업 스케줄러에 "apt-watcher-daily" 이 등록되었습니다.
  echo        9시에 PC가 꺼져 있었으면 다음에 켜질 때 바로 실행됩니다.
  echo        시간 변경: register_task.bat 08:30   /   삭제: unregister_task.bat
)
pause
