#!/usr/bin/env bash
# Mac/Linux 설치 + 매일 9시 cron 등록
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
.venv/bin/python -m playwright install chromium
[ -f .env ] || cp .env.example .env
.venv/bin/python -m apt_watcher setup-telegram
.venv/bin/python -m apt_watcher doctor || true
LINE="0 9 * * * cd $(pwd) && .venv/bin/python -m apt_watcher daily >> cron.log 2>&1"
( crontab -l 2>/dev/null | grep -v "apt_watcher daily"; echo "$LINE" ) | crontab -
echo "매일 오전 9시 자동 실행이 등록되었습니다 (crontab -l 로 확인)."
