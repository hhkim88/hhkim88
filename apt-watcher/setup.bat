@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   네이버 부동산 급매 감시기 - 설치
echo ============================================

where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo [오류] Python 이 없습니다. https://www.python.org/downloads/ 에서 설치하세요.
  echo        설치 화면에서 "Add python.exe to PATH" 를 꼭 체크하세요.
  pause & exit /b 1
)

if not exist .venv (
  echo [1/4] 가상환경 생성...
  %PY% -m venv .venv || (echo [오류] 가상환경 생성 실패 & pause & exit /b 1)
)
echo [2/4] 패키지 설치...
.venv\Scripts\python.exe -m pip install --upgrade pip -q
.venv\Scripts\python.exe -m pip install -r requirements.txt -q || (echo [오류] 패키지 설치 실패 & pause & exit /b 1)
echo [3/4] 브라우저(chromium) 설치 - 네이버 인증용...
.venv\Scripts\python.exe -m playwright install chromium

if not exist .env copy .env.example .env >nul

echo [4/4] 텔레그램 연결
.venv\Scripts\python.exe -m apt_watcher setup-telegram

echo.
echo 자가 진단을 실행합니다...
.venv\Scripts\python.exe -m apt_watcher doctor
echo.
echo 다음 단계: register_task.bat 을 실행하면 매일 오전 9시에 자동으로 메시지를 보냅니다.
pause
