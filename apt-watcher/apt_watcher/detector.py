"""급매 판정 로직."""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from typing import Optional

from .config import Complex
from .naver import Article, format_price


@dataclass
class Bargain:
    article: Article
    reasons: list[str]
    discount_pct: Optional[float] = None  # 기준가 대비 할인율


@dataclass
class ComplexReport:
    complex: Complex
    articles: list[Article]           # 평형 필터 통과 (중복 제거)
    reference_price: Optional[int]    # 만원
    reference_source: str             # '중간값' / '사용자 기준가' / '-'
    min_price: Optional[int]
    bargains: list[Bargain] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def has_bargain(self) -> bool:
        return bool(self.bargains)


def floor_number(floor_info: str) -> Optional[int]:
    """'5/25' -> 5, '저/25' -> 2, '중/25' -> None(중간), '고/25' -> None"""
    head = (floor_info or "").split("/")[0].strip()
    if head.isdigit():
        return int(head)
    if head.startswith("B") or head.startswith("지"):
        return 0
    if head == "저":
        return 2
    return None


def is_low_floor(floor_info: str) -> bool:
    n = floor_number(floor_info)
    return n is not None and n <= 3


def dedupe(articles: list[Article]) -> list[Article]:
    seen: dict[tuple, Article] = {}
    for a in articles:
        seen.setdefault(a.dedupe_key, a)
    return list(seen.values())


def has_keyword(a: Article, keywords: list[str]) -> Optional[str]:
    text = " ".join([a.description, *a.tags, a.area_name])
    for kw in keywords:
        if kw and re.search(re.escape(kw), text):
            return kw
    return None


def analyze(c: Complex, articles: list[Article], settings: dict) -> ComplexReport:
    arts = dedupe([a for a in articles if c.area_min <= a.area_exclusive <= c.area_max])
    arts.sort(key=lambda a: a.price)
    exclude_low = settings.get("exclude_low_floor", True)
    candidates = [a for a in arts if not (exclude_low and is_low_floor(a.floor_info))]

    ref, src = None, "-"
    if c.ref_price:
        ref, src = int(c.ref_price), "사용자 기준가"
    elif len(candidates) >= int(settings.get("min_listings_for_median", 3)):
        ref, src = int(statistics.median(a.price for a in candidates)), "현재 매물 중간값"

    disc_threshold = float(settings.get("discount_pct", 5))
    keywords = settings.get("keywords") or []
    bargains: list[Bargain] = []
    for a in candidates:
        if a.price <= 0:
            continue
        reasons: list[str] = []
        disc = None
        if ref:
            disc = (ref - a.price) / ref * 100
            if disc >= disc_threshold:
                reasons.append(f"{src}({format_price(ref)}) 대비 {disc:.1f}% 저렴")
        if c.target_price and a.price <= int(c.target_price):
            reasons.append(f"목표가 {format_price(int(c.target_price))} 이하")
        kw = has_keyword(a, keywords)
        if kw:
            reasons.append(f"'{kw}' 표기")
        if reasons:
            bargains.append(Bargain(a, reasons, disc))

    return ComplexReport(
        complex=c,
        articles=arts,
        reference_price=ref,
        reference_source=src,
        min_price=arts[0].price if arts else None,
        bargains=bargains,
    )
