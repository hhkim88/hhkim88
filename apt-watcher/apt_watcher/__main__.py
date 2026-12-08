"""CLI: python -m apt_watcher <명령>"""
from __future__ import annotations

import argparse
import logging
import sys

from dotenv import load_dotenv

from .config import BASE_DIR, DEFAULT_WATCHLIST, Complex, Watchlist
from .naver import NaverLandClient, format_price, parse_price
from .notifier import notify
from .runner import check_all, fmt_summary, loop, run_once
from .storage import Store


def price_arg(s: str) -> int:
    """'15억', '15억5000', '150000' 모두 허용 → 만원"""
    return parse_price(s)


def _utf8_console() -> None:
    """Windows 콘솔(cp949)에서 이모지/한글 출력 시 UnicodeEncodeError 방지."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv=None) -> int:
    _utf8_console()
    load_dotenv(BASE_DIR / ".env")
    p = argparse.ArgumentParser(prog="apt_watcher", description="네이버 부동산 급매 감시기")
    p.add_argument("-w", "--watchlist", default=str(DEFAULT_WATCHLIST))
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="감시 단지 목록")

    a = sub.add_parser("add", help="단지 추가")
    a.add_argument("name", help="표시 이름 (complex_no 없으면 검색어로도 사용)")
    a.add_argument("--complex-no", help="네이버 단지번호 (모르면 생략 → 자동 검색)")
    a.add_argument("--search", help="검색 키워드 (기본: name)")
    a.add_argument("--area-min", type=float, default=83, help="전용면적 하한 ㎡ (기본 83 = 국민평수)")
    a.add_argument("--area-max", type=float, default=86, help="전용면적 상한 ㎡ (기본 86)")
    a.add_argument("--target-price", type=price_arg, help="목표가 (예: 15억, 14억5000)")

    r = sub.add_parser("remove", help="단지 삭제")
    r.add_argument("key", help="이름 또는 단지번호")

    s = sub.add_parser("set", help="단지 설정 변경 (목표가/면적)")
    s.add_argument("key")
    s.add_argument("--area-min", type=float)
    s.add_argument("--area-max", type=float)
    s.add_argument("--target-price", type=price_arg)
    s.add_argument("--clear", choices=["target_price"], action="append")

    sr = sub.add_parser("search", help="네이버에서 단지 검색 (단지번호 확인용)")
    sr.add_argument("keyword")

    sub.add_parser("status", help="지금 바로 조회해서 현황 출력 (알림 이력 기록 안 함)")
    sub.add_parser("daily", help="지금 점검하고 '급매 있음/없음' 메시지 발송 (하루 1번 예약 실행용)")
    rn = sub.add_parser("run", help="1회 점검 (설정된 요약 시각이면 메시지 발송)")
    rn.add_argument("--summary", action="store_true", help="요약 알림도 강제로 발송")
    sub.add_parser("loop", help="자동 점검 (daily: 매일 요약 시각 1회, instant: 매시) — 계속 실행")
    sub.add_parser("test-notify", help="알림 채널 테스트")
    sub.add_parser("setup-telegram", help="텔레그램 봇 연결 (chat id 자동 확인 후 .env 저장)")
    sub.add_parser("doctor", help="설치·네이버 접속·텔레그램 자가 진단")

    args = p.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=([logging.StreamHandler()] if sys.stderr else [])  # pythonw(창 없음)에선 파일만
        + [logging.FileHandler(BASE_DIR / "apt_watcher.log", encoding="utf-8")],
    )
    wl = Watchlist.load(args.watchlist)

    if args.cmd == "list":
        if not wl.complexes:
            print("등록된 단지가 없습니다.")
        for i, c in enumerate(wl.complexes, 1):
            extra = []
            if c.target_price:
                extra.append(f"목표가 {format_price(c.target_price)}")
            print(f"{i}. {c.name} [단지번호 {c.complex_no or '미확인(첫 실행 시 자동 검색)'}] "
                  f"전용 {c.area_min:g}~{c.area_max:g}㎡ {' '.join(extra)}")
        return 0

    if args.cmd == "add":
        c = Complex(name=args.name, complex_no=args.complex_no, search=args.search or args.name,
                    area_min=args.area_min, area_max=args.area_max,
                    target_price=args.target_price)
        wl.add(c)
        wl.save()
        print(f"추가됨: {c.name}")
        return 0

    if args.cmd == "remove":
        c = wl.remove(args.key)
        wl.save()
        print(f"삭제됨: {c.name}")
        return 0

    if args.cmd == "set":
        c = wl.find(args.key)
        if not c:
            print(f"등록되지 않은 단지: {args.key}", file=sys.stderr)
            return 1
        for f in ("area_min", "area_max", "target_price"):
            v = getattr(args, f)
            if v is not None:
                setattr(c, f, v)
        for f in args.clear or []:
            setattr(c, f, None)
        wl.save()
        print(f"변경됨: {c}")
        return 0

    if args.cmd == "setup-telegram":
        from .setup_tools import setup_telegram
        return 0 if setup_telegram() else 1
    if args.cmd == "doctor":
        from .setup_tools import doctor
        return 0 if doctor(wl) else 1

    client = NaverLandClient(delay_sec=float(wl.settings.get("request_delay_sec", 2)))

    if args.cmd == "search":
        for item in client.search_complexes(args.keyword):
            print(f"{item.get('complexNo')}\t{item.get('complexName')}\t{item.get('cortarAddress', '')}")
        return 0
    if args.cmd == "status":
        print(fmt_summary(check_all(wl, client, Store())))
        return 0
    if args.cmd == "daily":
        run_once(wl, client, Store(), force_summary=True)
        return 0
    if args.cmd == "run":
        run_once(wl, client, Store(), force_summary=args.summary)
        return 0
    if args.cmd == "loop":
        loop(args.watchlist, Store())
        return 0
    if args.cmd == "test-notify":
        notify("테스트", "급매 감시기 알림 테스트입니다.")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
