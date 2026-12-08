"""PC 초기 설정 도우미: 텔레그램 자동 연결, 자가 진단."""
from __future__ import annotations

import os
import time
from pathlib import Path

import requests

from .config import BASE_DIR, Watchlist

ENV_PATH = BASE_DIR / ".env"


def _write_env(updates: dict[str, str], path: Path = ENV_PATH) -> None:
    """기존 .env 내용을 유지하면서 키만 갱신."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    done = set()
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if key in updates:
            lines[i] = f"{key}={updates[key]}"
            done.add(key)
    lines += [f"{k}={v}" for k, v in updates.items() if k not in done]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for k, v in updates.items():
        os.environ[k] = v


def find_chat_id(token: str, wait_sec: int = 120) -> str | None:
    """봇에게 온 최근 메시지에서 chat id 를 찾음. 없으면 wait_sec 동안 대기."""
    deadline = time.time() + wait_sec
    while True:
        r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=20)
        if r.status_code == 401 or r.status_code == 404:
            raise ValueError("봇 토큰이 올바르지 않습니다. @BotFather 가 준 토큰을 그대로 붙여넣으세요.")
        r.raise_for_status()
        for upd in reversed(r.json().get("result", [])):
            msg = upd.get("message") or upd.get("channel_post") or {}
            chat = msg.get("chat") or {}
            if chat.get("id"):
                return str(chat["id"])
        if time.time() > deadline:
            return None
        time.sleep(3)


def setup_telegram() -> bool:
    print("=== 텔레그램 연결 ===")
    print("1) 텔레그램에서 @BotFather 검색 → /newbot → 봇 이름 입력 → 토큰(예: 123456:ABC...)을 받습니다.")
    token = input("2) 받은 봇 토큰을 붙여넣고 Enter: ").strip()
    if not token:
        print("토큰이 비어 있어 취소합니다.")
        return False
    me = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=20)
    if me.status_code != 200:
        print("❌ 봇 토큰이 올바르지 않습니다.")
        return False
    username = me.json()["result"].get("username")
    print(f"3) 텔레그램에서 @{username} 을 열고 '시작(Start)'을 누르거나 아무 메시지나 보내세요. (2분 대기)")
    chat_id = find_chat_id(token)
    if not chat_id:
        print("❌ 메시지를 찾지 못했습니다. 봇에게 메시지를 보낸 뒤 다시 실행하세요.")
        return False
    _write_env({"TELEGRAM_BOT_TOKEN": token, "TELEGRAM_CHAT_ID": chat_id})
    from .notifier import send_telegram
    ok = send_telegram("✅ 급매 감시기 텔레그램 연결 완료! 매일 '급매 있음/없음'을 이곳으로 보내드립니다.")
    print("✅ 연결 완료 — 휴대폰에서 메시지를 확인하세요." if ok else "❌ 테스트 메시지 발송 실패")
    return ok


def doctor(wl: Watchlist) -> bool:
    """설치·네트워크·네이버·텔레그램을 차례로 점검하고 결과를 출력."""
    from .naver import NaverLandClient

    all_ok = True

    def check(name: str, fn):
        nonlocal all_ok
        try:
            msg = fn()
            print(f"✅ {name}: {msg}")
            return True
        except Exception as e:  # noqa: BLE001
            print(f"❌ {name}: {e}")
            all_ok = False
            return False

    print("=== 자가 진단 ===")
    check(".env 파일", lambda: "있음" if ENV_PATH.exists() else (_ for _ in ()).throw(
        FileNotFoundError("없음 — setup.bat 을 실행하거나 .env.example 을 .env 로 복사하세요")))

    def tg():
        t, c = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
        if not (t and c):
            raise RuntimeError("미설정 — `python -m apt_watcher setup-telegram` 실행")
        r = requests.get(f"https://api.telegram.org/bot{t}/getMe", timeout=15)
        if r.status_code != 200:
            raise RuntimeError(f"봇 토큰 오류 (HTTP {r.status_code})")
        return f"@{r.json()['result']['username']} 연결됨"
    check("텔레그램", tg)

    client = NaverLandClient(delay_sec=float(wl.settings.get("request_delay_sec", 2)))

    def token():
        client._ensure_token()
        return "인증 토큰 획득"
    if not check("네이버 부동산 접속", token):
        print("   → 회사/학교망·VPN·해외IP 에서는 차단될 수 있습니다. 집 인터넷에서 다시 시도하세요.")
        print("   → `pip install playwright && python -m playwright install chromium` 후 재시도하세요.")
        return False

    for c in wl.complexes:
        def one(c=c):
            if not c.complex_no:
                from .runner import resolve_complex_no
                c.complex_no = resolve_complex_no(client, c)
                if not c.complex_no:
                    raise RuntimeError(f"단지 검색 실패 (검색어: {c.search or c.name})")
                wl.save()
            arts = client.get_sale_articles(c.complex_no, c.area_min, c.area_max)
            return f"단지번호 {c.complex_no}, 국민평수 매매 {len(arts)}건"
        check(f"단지 조회 — {c.name}", one)

    print("\n모든 점검 통과! `python -m apt_watcher daily` 로 첫 메시지를 받아보세요." if all_ok
          else "\n❌ 항목을 해결한 뒤 다시 실행하세요. 해결이 안 되면 위 출력을 그대로 공유해 주세요.")
    return all_ok
