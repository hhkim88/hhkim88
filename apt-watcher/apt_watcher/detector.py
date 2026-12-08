"""급매 판정 로직.

핵심 규칙: 같은 층 구간(저층/중층/고층) 안에서, 다른 매물들의 최저가보다
`low_gap_manwon`(기본 1,000만원) 이상 싸게 나온 매물 = 급매.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from .config import Complex
from .naver import Article, format_gap, format_price

BANDS = ("저층", "중층", "고층")


@dataclass
class Bargain:
    article: Article
    reasons: list[str]
    gap: Optional[int] = None  # 기존 최저가 대비 싼 금액(만원)


@dataclass
class BandStat:
    count: int
    min_price: Optional[int]


@dataclass
class ComplexReport:
    complex: Complex
    articles: list[Article]                 # 평형 필터 통과 (중복 제거)
    bands: dict[str, BandStat] = field(default_factory=dict)
    bargains: list[Bargain] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def has_bargain(self) -> bool:
        return bool(self.bargains)

    @property
    def min_price(self) -> Optional[int]:
        return min((a.price for a in self.articles), default=None)


def floor_band(floor_info: str) -> str:
    """'저/25'→저층, '12/25'→중층(전체 층수 3등분), 'B1/20'→저층. 판단 불가 시 '기타'."""
    parts = (floor_info or "").split("/")
    head = parts[0].strip()
    total = parts[1].strip() if len(parts) > 1 else ""
    if head in ("저", "중", "고"):
        return head + "층"
    if head.upper().startswith("B") or head.startswith("지"):
        return "저층"
    if head.isdigit():
        f = int(head)
        if total.isdigit() and int(total) > 0:
            t = int(total)
            if f <= t / 3:
                return "저층"
            return "중층" if f <= t * 2 / 3 else "고층"
        return "저층" if f <= 3 else "기타"
    return "기타"


def dedupe(articles: list[Article]) -> list[Article]:
    seen: dict[tuple, Article] = {}
    for a in articles:
        seen.setdefault(a.dedupe_key, a)
    return list(seen.values())


def _same_unit(a: Article, b: Article) -> bool:
    """정확한 층이 공개된 경우, 같은 동·같은 층이면 같은 집(다른 중개사/다른 호가)으로 간주."""
    head = (a.floor_info or "").split("/")[0]
    return head.isdigit() and a.building == b.building and a.floor_info == b.floor_info


def has_keyword(a: Article, keywords: list[str]) -> Optional[str]:
    text = " ".join([a.description, *a.tags])
    for kw in keywords:
        if kw and re.search(re.escape(kw), text):
            return kw
    return None


def analyze(c: Complex, articles: list[Article], settings: dict,
            known_ids: Optional[set[str]] = None) -> ComplexReport:
    """known_ids: 이전 점검부터 있던 매물 번호. 주어지면 '기존 최저가'를 이 매물들로만 계산
    (싼 매물 여러 개가 동시에 새로 나와도 서로를 기준 삼아 놓치지 않도록)."""
    arts = dedupe([a for a in articles if c.area_min <= a.area_exclusive <= c.area_max and a.price > 0])
    arts.sort(key=lambda a: a.price)
    gap_min = int(settings.get("low_gap_manwon", 1000))
    keywords = settings.get("keywords") or []

    by_band: dict[str, list[Article]] = {}
    for a in arts:
        by_band.setdefault(floor_band(a.floor_info), []).append(a)
    bands = {b: BandStat(len(by_band.get(b, [])), min((a.price for a in by_band.get(b, [])), default=None))
             for b in (*BANDS, "기타") if b in by_band or b in BANDS}

    bargains: list[Bargain] = []
    for band, group in by_band.items():
        for a in group:
            reasons: list[str] = []
            gap = None
            others_all = [o for o in group if o is not a and not _same_unit(o, a)]
            is_new = bool(known_ids) and a.article_no not in known_ids
            others_known = [o for o in others_all if is_new and o.article_no in known_ids]
            others = [o.price for o in (others_known or others_all)]
            if others and band != "기타":
                prev_low = min(others)
                if prev_low - a.price >= gap_min:
                    gap = prev_low - a.price
                    reasons.append(f"{band} 기존 최저가 {format_price(prev_low)}보다 {format_gap(gap)} 저렴")
            if c.target_price and a.price <= int(c.target_price):
                reasons.append(f"목표가 {format_price(int(c.target_price))} 이하")
            kw = has_keyword(a, keywords)
            if kw:
                reasons.append(f"'{kw}' 표기")
            if reasons:
                bargains.append(Bargain(a, reasons, gap))
    bargains.sort(key=lambda b: (BANDS.index(floor_band(b.article.floor_info))
                                 if floor_band(b.article.floor_info) in BANDS else 9, b.article.price))
    return ComplexReport(complex=c, articles=arts, bands=bands, bargains=bargains)
