from datetime import datetime

import pytest

from apt_watcher.config import Complex, Watchlist
from apt_watcher.detector import analyze, floor_number
from apt_watcher.naver import format_price, parse_article, parse_price
from apt_watcher.runner import run_once
from apt_watcher.storage import Store

SETTINGS = {"discount_pct": 5, "keywords": ["급매", "급처"], "exclude_low_floor": True,
            "min_listings_for_median": 3, "daily_summary_hour": 9}


def raw(no, price, floor="10/25", area2=84.97, area1=112.4, desc="", building="101동", tags=()):
    return {"articleNo": str(no), "tradeTypeName": "매매", "dealOrWarrantPrc": price,
            "area1": area1, "area2": area2, "areaName": "112A", "floorInfo": floor,
            "buildingName": building, "direction": "남향", "articleConfirmYmd": "20261201",
            "articleFeatureDesc": desc, "tagList": list(tags), "realtorName": "OO공인"}


def arts(raws, cno="111"):
    return [parse_article(r, cno) for r in raws]


@pytest.mark.parametrize("text,expected", [
    ("15억 5,000", 155000), ("15억", 150000), ("9,800", 9800), ("14억5000", 145000), ("", 0)])
def test_parse_price(text, expected):
    assert parse_price(text) == expected


def test_format_price():
    assert format_price(155000) == "15억 5,000"
    assert format_price(150000) == "15억"


def test_floor_number():
    assert floor_number("5/25") == 5
    assert floor_number("저/25") == 2
    assert floor_number("고/25") is None


def test_analyze_median_rule_and_area_filter():
    c = Complex(name="A", complex_no="111")
    a = arts([
        raw(1, "16억"), raw(2, "16억 2,000", building="102동"), raw(3, "16억 5,000", building="103동"),
        raw(4, "15억", building="104동"),                    # 중간값 16억1천 대비 6.8% ↓ → 급매
        raw(5, "13억", floor="2/25", building="105동"),       # 저층 → 제외
        raw(6, "11억", area2=59.9, area1=80),               # 59㎡ → 평형 필터 제외
    ])
    rep = analyze(c, a, SETTINGS)
    assert len(rep.articles) == 5
    assert rep.reference_price == 161000
    assert [b.article.article_no for b in rep.bargains] == ["4"]


def test_keyword_and_target_rules():
    c = Complex(name="A", complex_no="111", target_price=158000)
    a = arts([raw(1, "16억", desc="급매! 올수리"), raw(2, "15억 8,000", building="102동"),
              raw(3, "16억 5,000", building="103동")])
    rep = analyze(c, a, SETTINGS)
    ids = {b.article.article_no: b.reasons for b in rep.bargains}
    assert "급매" in ids["1"][0]
    assert any("목표가" in r for r in ids["2"])
    assert "3" not in ids


def test_dedupe_same_unit_multiple_realtors():
    c = Complex(name="A", complex_no="111")
    a = arts([raw(1, "16억"), raw(2, "16억"), raw(3, "17억", building="102동")])
    assert len(analyze(c, a, SETTINGS).articles) == 2


class FakeClient:
    def __init__(self, data):
        self.data = data  # complex_no -> raws

    def search_complexes(self, kw):
        return [{"complexNo": "999", "complexName": kw}]

    def get_sale_articles(self, cno, amin, amax):
        return arts(self.data.get(cno, []), cno)


def test_run_once_alerts_once_and_detects_price_drop(tmp_path, capsys):
    wl = Watchlist(complexes=[Complex(name="송파레미니스1단지", search="송파레미니스1단지")],
                   settings=dict(SETTINGS), path=tmp_path / "w.yaml")
    store = Store(":memory:")
    base = [raw(1, "16억"), raw(2, "16억 2,000", building="102동"), raw(3, "16억 5,000", building="103동"),
            raw(4, "15억", building="104동")]
    client = FakeClient({"999": base})
    t = datetime(2026, 12, 2, 10)

    run_once(wl, client, store, t)
    assert wl.complexes[0].complex_no == "999"           # 자동 검색 & 저장
    assert "급매 알림 1건" in capsys.readouterr().out

    run_once(wl, client, store, t)                         # 같은 매물 → 재알림 없음
    assert "급매 알림" not in capsys.readouterr().out

    client.data["999"][2] = raw(3, "16억 3,000", building="103동")  # 가격 인하
    run_once(wl, client, store, t)
    out = capsys.readouterr().out
    assert "가격 인하 16억 5,000 → 16억 3,000" in out


def test_daily_summary_once_per_day(tmp_path, capsys):
    wl = Watchlist(complexes=[Complex(name="감일파크센트레빌", complex_no="555")],
                   settings=dict(SETTINGS), path=tmp_path / "w.yaml")
    store = Store(":memory:")
    client = FakeClient({"555": [raw(1, "15억"), raw(2, "15억 1,000", building="2동"),
                                 raw(3, "15억 2,000", building="3동")]})
    run_once(wl, client, store, datetime(2026, 12, 2, 9))
    assert "급매 없음 — 일일 요약" in capsys.readouterr().out
    run_once(wl, client, store, datetime(2026, 12, 2, 9, 30))
    assert "일일 요약" not in capsys.readouterr().out


def test_watchlist_add_remove_roundtrip(tmp_path):
    p = tmp_path / "w.yaml"
    wl = Watchlist(path=p)
    wl.add(Complex(name="X", complex_no="1"))
    wl.save()
    wl2 = Watchlist.load(p)
    assert wl2.find("X").complex_no == "1"
    with pytest.raises(ValueError):
        wl2.add(Complex(name="X"))
    wl2.remove("1")
    assert not wl2.complexes
