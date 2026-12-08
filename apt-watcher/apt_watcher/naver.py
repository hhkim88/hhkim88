"""네이버 부동산(new.land.naver.com) 비공식 API 클라이언트.

네이버는 공식 API를 제공하지 않으므로 웹사이트가 내부적으로 사용하는 API를 호출합니다.
사이트 구조가 바뀌면 동작하지 않을 수 있습니다. 반드시 한국 IP(개인 PC)에서 실행하세요.
"""
from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Optional

import requests

log = logging.getLogger(__name__)

BASE = "https://new.land.naver.com"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


class NaverLandError(RuntimeError):
    pass


@dataclass
class Article:
    article_no: str
    complex_no: str
    trade_type: str
    price: int  # 만원
    price_text: str
    area_supply: float  # 공급면적 ㎡
    area_exclusive: float  # 전용면적 ㎡
    area_name: str
    floor_info: str
    building: str
    direction: str
    confirm_ymd: str
    description: str
    tags: list[str]
    realtor: str

    @property
    def url(self) -> str:
        return f"{BASE}/complexes/{self.complex_no}?articleNo={self.article_no}"

    @property
    def pyeong(self) -> int:
        return round(self.area_supply / 3.3058) if self.area_supply else 0

    @property
    def dedupe_key(self) -> tuple:
        """동일 호수를 여러 중개사가 올린 경우를 묶기 위한 키."""
        return (self.building, self.floor_info, self.area_name, self.price)


def parse_price(text: str) -> int:
    """'15억 5,000' -> 155000 (만원), '9,800' -> 9800, '15억' -> 150000."""
    if text is None:
        return 0
    s = str(text).replace(",", "").replace(" ", "")
    if not s:
        return 0
    total = 0
    if "억" in s:
        eok, _, rest = s.partition("억")
        total += int(float(eok) * 10000) if eok else 0
        s = rest
    s = s.replace("만", "").replace("원", "")
    if s:
        total += int(float(s))
    return total


def format_price(manwon: int) -> str:
    eok, man = divmod(int(manwon), 10000)
    if eok and man:
        return f"{eok}억 {man:,}"
    if eok:
        return f"{eok}억"
    return f"{man:,}만"


def format_gap(manwon: int) -> str:
    """금액 차이 표기: 1000 → '1,000만원', 10000 → '1억원', 12000 → '1억 2,000만원'"""
    eok, man = divmod(int(manwon), 10000)
    if eok and man:
        return f"{eok}억 {man:,}만원"
    return f"{eok}억원" if eok else f"{man:,}만원"


def parse_article(raw: dict, complex_no: str) -> Article:
    price_text = raw.get("dealOrWarrantPrc") or ""
    return Article(
        article_no=str(raw.get("articleNo")),
        complex_no=str(complex_no),
        trade_type=raw.get("tradeTypeName") or "",
        price=parse_price(price_text),
        price_text=price_text,
        area_supply=float(raw.get("area1") or 0),
        area_exclusive=float(raw.get("area2") or 0),
        area_name=str(raw.get("areaName") or ""),
        floor_info=raw.get("floorInfo") or "",
        building=raw.get("buildingName") or "",
        direction=raw.get("direction") or "",
        confirm_ymd=str(raw.get("articleConfirmYmd") or ""),
        description=raw.get("articleFeatureDesc") or "",
        tags=list(raw.get("tagList") or []),
        realtor=raw.get("realtorName") or "",
    )


class NaverLandClient:
    def __init__(self, delay_sec: float = 2.0, token: Optional[str] = None):
        self.delay_sec = delay_sec
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": UA,
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "ko-KR,ko;q=0.9",
                "Referer": f"{BASE}/complexes",
            }
        )
        self._token = token or os.getenv("NAVER_LAND_TOKEN") or None
        self._last_call = 0.0

    # ---------- 토큰 ----------
    def _fetch_token_http(self) -> Optional[str]:
        r = self.session.get(f"{BASE}/complexes", timeout=15)
        m = JWT_RE.search(r.text)
        return m.group(0) if m else None

    def _fetch_token_browser(self) -> Optional[str]:
        """Playwright 로 페이지를 띄워 API 요청의 Authorization 헤더를 가로챔."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return None
        token: dict = {}
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(user_agent=UA)

            def on_request(req):
                auth = req.headers.get("authorization", "")
                if "/api/" in req.url and auth.startswith("Bearer "):
                    token.setdefault("v", auth.split(" ", 1)[1])
                    cookies = page.context.cookies()
                    for c in cookies:
                        self.session.cookies.set(c["name"], c["value"], domain=c["domain"])

            page.on("request", on_request)
            page.goto(f"{BASE}/complexes?ms=37.4979,127.1270,16&a=APT&e=RETAIL", wait_until="networkidle")
            page.wait_for_timeout(3000)
            browser.close()
        return token.get("v")

    def _ensure_token(self, force: bool = False) -> None:
        if self._token and not force:
            return
        tok = None
        try:
            tok = self._fetch_token_http()
        except requests.RequestException as e:
            log.warning("토큰(HTTP) 획득 실패: %s", e)
        if not tok:
            tok = self._fetch_token_browser()
        if not tok:
            raise NaverLandError(
                "네이버 부동산 인증 토큰을 얻지 못했습니다. "
                "`pip install playwright && playwright install chromium` 후 재시도하거나 "
                ".env 의 NAVER_LAND_TOKEN 을 지정하세요."
            )
        self._token = tok
        self.session.headers["Authorization"] = f"Bearer {tok}"

    # ---------- 공통 호출 ----------
    def _get(self, path: str, params: dict, referer: Optional[str] = None) -> dict:
        self._ensure_token()
        self.session.headers["Authorization"] = f"Bearer {self._token}"
        for attempt in range(4):
            wait = self.delay_sec - (time.time() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            headers = {"Referer": referer} if referer else {}
            r = self.session.get(f"{BASE}{path}", params=params, headers=headers, timeout=20)
            self._last_call = time.time()
            if r.status_code == 401:
                log.info("토큰 만료 — 재발급")
                self._ensure_token(force=True)
                continue
            if r.status_code == 429:
                backoff = 30 * (attempt + 1)
                log.warning("요청 제한(429) — %s초 대기", backoff)
                time.sleep(backoff)
                continue
            if r.status_code != 200:
                raise NaverLandError(f"HTTP {r.status_code}: {r.text[:200]}")
            return r.json()
        raise NaverLandError(f"요청 실패(재시도 초과): {path}")

    # ---------- 기능 ----------
    def search_complexes(self, keyword: str) -> list[dict]:
        """키워드로 단지 검색 → [{'complexNo','complexName','cortarAddress',...}]"""
        data = self._get("/api/search", {"keyword": keyword, "page": 1})
        return data.get("complexes") or []

    def get_sale_articles(
        self, complex_no: str, area_min: float = 0, area_max: float = 900
    ) -> list[Article]:
        """단지의 매매(A1) 매물 전체. 전용면적 필터는 클라이언트에서도 재확인."""
        articles: list[Article] = []
        page = 1
        referer = f"{BASE}/complexes/{complex_no}?a=APT:ABYG:JGC&b=A1&e=RETAIL"
        while page <= 30:
            params = {
                "realEstateType": "APT:ABYG:JGC",
                "tradeType": "A1",
                "tag": "::::::::",
                "rentPriceMin": 0, "rentPriceMax": 900000000,
                "priceMin": 0, "priceMax": 900000000,
                "areaMin": 0, "areaMax": 900000000,
                "showArticle": "false",
                "sameAddressGroup": "false",
                "priceType": "RETAIL",
                "page": page,
                "complexNo": complex_no,
                "type": "list",
                "order": "prc",
            }
            data = self._get(f"/api/articles/complex/{complex_no}", params, referer)
            for raw in data.get("articleList") or []:
                a = parse_article(raw, complex_no)
                if a.trade_type and a.trade_type != "매매":
                    continue
                if area_min <= a.area_exclusive <= area_max:
                    articles.append(a)
            if not data.get("isMoreData"):
                break
            page += 1
        return articles
