"""1회 점검 / 매시 반복 실행."""
from __future__ import annotations

import logging
import random
import time
from datetime import datetime, timedelta
from typing import Optional

from .config import Complex, Watchlist
from .detector import Bargain, ComplexReport, analyze, floor_band
from .naver import NaverLandClient, NaverLandError, format_price
from .notifier import notify
from .storage import Store

log = logging.getLogger(__name__)


def resolve_complex_no(client: NaverLandClient, c: Complex) -> Optional[str]:
    keyword = c.search or c.name
    results = client.search_complexes(keyword)
    if not results:
        return None
    norm = lambda s: (s or "").replace(" ", "")  # noqa: E731
    exact = [r for r in results if norm(r.get("complexName")) == norm(keyword)]
    pick = (exact or results)[0]
    log.info("단지 검색 '%s' → %s (%s, %s)", keyword, pick.get("complexNo"),
             pick.get("complexName"), pick.get("cortarAddress", ""))
    return str(pick.get("complexNo"))


def fmt_article_line(b: Bargain) -> str:
    a = b.article
    return (
        f"• [{floor_band(a.floor_info)}] {format_price(a.price)} | {a.building} {a.floor_info}층 | 전용{a.area_exclusive:g}㎡({a.area_name}) {a.direction}\n"
        f"  사유: {', '.join(b.reasons)}\n"
        + (f"  {a.description[:60]}\n" if a.description else "")
        + f"  {a.realtor} | 확인 {a.confirm_ymd}\n"
        f"  {a.url}"
    )


def fmt_summary(reports: list[ComplexReport], new_ids: Optional[set[str]] = None) -> str:
    lines = []
    for r in reports:
        c = r.complex
        head = f"■ {c.name} (전용 {c.area_min:g}~{c.area_max:g}㎡)"
        if r.error:
            lines.append(f"{head}\n  ⚠️ 조회 실패: {r.error}")
            continue
        status = f"🔥 급매 {len(r.bargains)}건" if r.has_bargain else "급매 없음"
        lines.append(f"{head}\n  {status} | 매물 {len(r.articles)}건")
        for band, st in r.bands.items():
            if band == "기타" and not st.count:
                continue
            low = format_price(st.min_price) if st.min_price else "-"
            lines.append(f"  - {band}: 최저 {low} ({st.count}건)")
        for b in r.bargains[:5]:
            mark = "🆕 " if new_ids and b.article.article_no in new_ids else ""
            lines.append("  " + mark + fmt_article_line(b).replace("\n", "\n  "))
        if len(r.bargains) > 5:
            lines.append(f"  … 외 {len(r.bargains) - 5}건")
    return "\n".join(lines)


def check_all(wl: Watchlist, client: NaverLandClient, store: Optional[Store] = None) -> list[ComplexReport]:
    reports: list[ComplexReport] = []
    dirty = False
    for c in wl.complexes:
        try:
            if not c.complex_no:
                c.complex_no = resolve_complex_no(client, c)
                if not c.complex_no:
                    raise NaverLandError(f"단지를 찾지 못했습니다(검색어: {c.search or c.name})")
                dirty = True
            arts = client.get_sale_articles(c.complex_no, c.area_min, c.area_max)
            known = store.known_ids(c.complex_no) if store else None
            reports.append(analyze(c, arts, wl.settings, known))
        except Exception as e:  # noqa: BLE001  — 한 단지 실패가 전체를 막지 않도록
            log.exception("%s 조회 실패", c.name)
            reports.append(ComplexReport(c, [], error=str(e)))
    if dirty:
        wl.save()
    return reports


def _collect_new(reports: list[ComplexReport], wl: Watchlist, store: Store) -> list[tuple[ComplexReport, Bargain]]:
    """매물 이력 저장 + 가격 인하 반영 후, 아직 알리지 않은 급매 목록 반환."""
    new_alerts: list[tuple[ComplexReport, Bargain]] = []
    alert_drop = bool(wl.settings.get("alert_price_drop"))
    for r in reports:
        if r.error:
            continue
        drops = store.upsert(r.articles)
        by_no = {b.article.article_no: b for b in r.bargains}
        # 가격 인하: 급매면 사유에 표시, 설정(alert_price_drop) 시 급매가 아니어도 알림
        for a in r.articles:
            if a.article_no in drops and (alert_drop or a.article_no in by_no):
                reason = f"가격 인하 {format_price(drops[a.article_no])} → {format_price(a.price)}"
                if a.article_no in by_no:
                    by_no[a.article_no].reasons.append(reason)
                else:
                    b = Bargain(a, [reason])
                    r.bargains.append(b)
                    by_no[a.article_no] = b
        for b in r.bargains:
            if not store.already_alerted(b.article.article_no, b.article.price):
                new_alerts.append((r, b))
    return new_alerts


def daily_title(reports: list[ComplexReport], now: datetime) -> str:
    n = sum(len(r.bargains) for r in reports)
    errors = sum(1 for r in reports if r.error)
    head = f"🔥 급매 있음 ({n}건)" if n else "✅ 급매 없음"
    tail = f" ⚠️조회실패 {errors}곳" if errors else ""
    return f"{head} — {now:%m/%d} 일일 점검{tail}"


def run_once(wl: Watchlist, client: NaverLandClient, store: Store,
             now: Optional[datetime] = None, force_summary: bool = False) -> list[ComplexReport]:
    """점검 1회.

    notify_mode = daily  : 하루 1번 요약(급매 있음/없음)만 발송 (기본)
    notify_mode = instant: 신규 급매는 즉시 발송 + 하루 1번 요약
    force_summary=True 이면 시각과 관계없이 요약을 발송.
    """
    now = now or datetime.now()
    mode = str(wl.settings.get("notify_mode", "daily"))
    reports = check_all(wl, client, store)
    new_alerts = _collect_new(reports, wl, store)
    new_ids = {b.article.article_no for _, b in new_alerts}

    if mode == "instant" and new_alerts:
        lines = []
        for c_name in dict.fromkeys(r.complex.name for r, _ in new_alerts):
            lines.append(f"■ {c_name}")
            lines += [fmt_article_line(b) for r, b in new_alerts if r.complex.name == c_name]
        notify(f"🔥 급매 알림 {len(new_alerts)}건 ({now:%m/%d %H시})", "\n".join(lines))
        for _, b in new_alerts:
            store.mark_alerted(b.article.article_no, b.article.price)
        new_ids = set()

    summary_hour = wl.settings.get("daily_summary_hour")
    today = now.strftime("%Y-%m-%d")
    if force_summary or (
        summary_hour is not None and now.hour == int(summary_hour)
        and store.get_meta("last_summary") != today
    ):
        notify(daily_title(reports, now), fmt_summary(reports, new_ids))
        store.set_meta("last_summary", today)
        for _, b in new_alerts:
            store.mark_alerted(b.article.article_no, b.article.price)
    else:
        log.info("[%s] 점검 완료 (급매 %d건, 신규 %d건) — 요약 발송 시각 아님",
                 now.strftime("%m/%d %H:%M"), sum(len(r.bargains) for r in reports), len(new_alerts))
    return reports


def _in_active_hours(hour: int, active: list[int]) -> bool:
    start, end = int(active[0]), int(active[1])
    return start <= hour <= end if start <= end else (hour >= start or hour <= end)


def _next_run(now: datetime, wl: Watchlist) -> datetime:
    if str(wl.settings.get("notify_mode", "daily")) == "daily" and wl.settings.get("daily_summary_hour") is not None:
        t = now.replace(hour=int(wl.settings["daily_summary_hour"]), minute=0, second=0, microsecond=0)
        return t if t > now else t + timedelta(days=1)
    return (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)


def loop(wl_path, store: Store) -> None:
    """daily 모드: 매일 요약 시각에 1회 / instant 모드: 매시 정각 점검. Ctrl+C 로 종료."""
    log.info("자동 점검 시작 (종료: Ctrl+C)")
    client: Optional[NaverLandClient] = None
    while True:
        wl = Watchlist.load(wl_path)  # 실행 중 watchlist 수정도 반영
        if client is None:
            client = NaverLandClient(delay_sec=float(wl.settings.get("request_delay_sec", 2)))
        now = datetime.now()
        daily = str(wl.settings.get("notify_mode", "daily")) == "daily"
        if daily or _in_active_hours(now.hour, wl.settings.get("active_hours", [0, 23])):
            try:
                run_once(wl, client, store, now)
            except Exception:  # noqa: BLE001
                log.exception("점검 중 오류")
        nxt = _next_run(datetime.now(), wl)
        sleep_s = (nxt - datetime.now()).total_seconds() + random.uniform(0, 120)
        log.info("다음 점검: %s", (datetime.now() + timedelta(seconds=sleep_s)).strftime("%m/%d %H:%M:%S"))
        time.sleep(max(sleep_s, 1))
