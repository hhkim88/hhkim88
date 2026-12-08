from datetime import datetime

import pytest

from apt_watcher.config import Complex, Watchlist
from apt_watcher.detector import analyze, floor_band
from apt_watcher.naver import format_price, parse_article, parse_price
from apt_watcher.runner import run_once
from apt_watcher.storage import Store

SETTINGS = {"low_gap_manwon": 1000, "keywords": [], "alert_price_drop": False, "daily_summary_hour": 9}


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


def test_format_gap():
    from apt_watcher.naver import format_gap
    assert [format_gap(x) for x in (1000, 10000, 12000)] == ["1,000만원", "1억원", "1억 2,000만원"]


def test_format_price():
    assert format_price(155000) == "15억 5,000"
    assert format_price(150000) == "15억"


def test_floor_band():
    assert floor_band("저/25") == "저층"
    assert floor_band("고/25") == "고층"
    assert floor_band("3/25") == "저층"
    assert floor_band("12/25") == "중층"
    assert floor_band("20/25") == "고층"
    assert floor_band("B1/20") == "저층"


def test_gap_rule_by_floor_band():
    c = Complex(name="A", complex_no="111")
    a = arts([
        raw(1, "16억", floor="20/25"), raw(2, "16억 3,000", floor="22/25", building="102동"),
        raw(3, "15억", floor="18/25", building="103동"),    # 고층 최저 16억보다 1억 ↓ → 급매
        raw(4, "15억 5,000", floor="12/25"), raw(5, "15억 6,000", floor="13/25", building="102동"),
        raw(6, "15억 4,500", floor="11/25", building="103동"),  # 중층 최저 15.5억보다 500만 ↓ → 아님
        raw(7, "14억", floor="저/25"),                     # 저층 1건뿐 → 비교 대상 없음
        raw(8, "11억", area2=59.9, area1=80),             # 59㎡ → 평형 필터 제외
    ])
    rep = analyze(c, a, SETTINGS)
    assert len(rep.articles) == 7
    assert [b.article.article_no for b in rep.bargains] == ["3"]
    assert rep.bargains[0].gap == 10000
    assert rep.bands["고층"].min_price == 150000 and rep.bands["저층"].count == 1


def test_gap_exactly_1000_is_bargain():
    c = Complex(name="A", complex_no="111")
    rep = analyze(c, arts([raw(1, "16억"), raw(2, "15억 9,000", building="102동")]), SETTINGS)
    assert [b.article.article_no for b in rep.bargains] == ["2"]


def test_two_new_cheap_listings_use_existing_low():
    c = Complex(name="A", complex_no="111")
    a = arts([raw(1, "16억"), raw(2, "16억 500", building="102동"),
              raw(3, "15억", building="103동"), raw(4, "15억 1,000", building="104동")])
    # 1,2는 기존 매물, 3,4는 이번에 새로 나온 매물
    rep = analyze(c, a, SETTINGS, known_ids={"1", "2"})
    assert sorted(b.article.article_no for b in rep.bargains) == ["3", "4"]
    # 기존 매물 정보가 없으면 서로 비교해 3만 급매
    rep = analyze(c, a, SETTINGS)
    assert [b.article.article_no for b in rep.bargains] == ["3"]


def test_same_unit_different_price_not_compared_with_itself():
    c = Complex(name="A", complex_no="111")
    a = arts([raw(1, "15억"), raw(2, "16억")])
    # 101동 10층 한 집을 두 중개사가 다른 호가로 → 자기 자신과 비교하지 않음
    ids = [b.article.article_no for b in analyze(c, a, SETTINGS).bargains]
    assert ids == []


def test_keyword_and_target_rules():
    c = Complex(name="A", complex_no="111", target_price=158000)
    a = arts([raw(1, "16억", desc="급매! 올수리"), raw(2, "15억 8,000", building="102동"),
              raw(3, "16억 5,000", building="103동")])
    rep = analyze(c, a, dict(SETTINGS, keywords=["급매"]))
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
                   settings=dict(SETTINGS, notify_mode="instant"), path=tmp_path / "w.yaml")
    store = Store(":memory:")
    base = [raw(1, "16억"), raw(2, "16억 2,000", building="102동"), raw(3, "16억 5,000", building="103동"),
            raw(4, "15억", building="104동")]   # 4: 기존 최저 16억보다 1억 ↓
    client = FakeClient({"999": base})
    t = datetime(2026, 12, 2, 10)

    run_once(wl, client, store, t)
    assert wl.complexes[0].complex_no == "999"           # 자동 검색 & 저장
    assert "급매 알림 1건" in capsys.readouterr().out

    run_once(wl, client, store, t)                         # 같은 매물 → 재알림 없음
    assert "급매 알림" not in capsys.readouterr().out

    client.data["999"][2] = raw(3, "16억 3,000", building="103동")  # 인하했지만 급매 아님 → 알림 없음
    run_once(wl, client, store, t)
    assert "급매 알림" not in capsys.readouterr().out

    client.data["999"][0] = raw(1, "14억 8,000")   # 기존 매물이 14.8억으로 인하 → 다른 기존 최저(15억)보다 2천↓
    run_once(wl, client, store, t)
    out = capsys.readouterr().out
    assert "급매 알림 1건" in out and "가격 인하 16억 → 14억 8,000" in out


def test_daily_summary_once_per_day(tmp_path, capsys):
    wl = Watchlist(complexes=[Complex(name="감일파크센트레빌", complex_no="555")],
                   settings=dict(SETTINGS), path=tmp_path / "w.yaml")
    store = Store(":memory:")
    client = FakeClient({"555": [raw(1, "15억"), raw(2, "15억 500", building="2동"),
                                 raw(3, "15억 2,000", building="3동")]})
    run_once(wl, client, store, datetime(2026, 12, 2, 9))
    assert "✅ 급매 없음 — 12/02 일일 점검" in capsys.readouterr().out
    run_once(wl, client, store, datetime(2026, 12, 2, 9, 30))
    assert "일일 점검" not in capsys.readouterr().out


def test_daily_mode_one_message_with_bargain(tmp_path, capsys):
    wl = Watchlist(complexes=[Complex(name="송파레미니스2단지", complex_no="777")],
                   settings=dict(SETTINGS, notify_mode="daily"), path=tmp_path / "w.yaml")
    store = Store(":memory:")
    client = FakeClient({"777": [raw(1, "16억"), raw(2, "16억 2,000", building="102동"),
                                 raw(3, "15억", building="103동")]})
    run_once(wl, client, store, datetime(2026, 12, 2, 10))      # 요약 시각(9시) 아님 → 메시지 없음
    assert "=====" not in capsys.readouterr().out
    run_once(wl, client, store, datetime(2026, 12, 3, 9))       # 9시 → 하루 1번 메시지
    out = capsys.readouterr().out
    assert "🔥 급매 있음 (1건) — 12/03 일일 점검" in out and "🆕" in out
    assert "고층" in out or "중층" in out
    run_once(wl, client, store, datetime(2026, 12, 4, 9))       # 다음날: 같은 급매, 신규 표시 없음
    out = capsys.readouterr().out
    assert "🔥 급매 있음 (1건)" in out and "🆕" not in out


def test_error_reported_in_daily_message(tmp_path, capsys):
    class Broken(FakeClient):
        def get_sale_articles(self, *a):
            raise RuntimeError("HTTP 403")
    wl = Watchlist(complexes=[Complex(name="X", complex_no="1")], settings=dict(SETTINGS), path=tmp_path / "w.yaml")
    run_once(wl, Broken({}), Store(":memory:"), datetime(2026, 12, 2, 9))
    out = capsys.readouterr().out
    assert "조회실패 1곳" in out and "HTTP 403" in out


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


def test_mobile_fallback(monkeypatch):
    from apt_watcher.naver import NaverLandClient, NaverLandError

    class Resp:
        status_code = 200
        text = ""
        def __init__(self, data): self._d = data
        def json(self): return self._d

    pages = {1: {"result": {"moreDataYn": "Y", "list": [
                 {"atclNo": "1", "tradTpNm": "매매", "prc": 155000, "hanPrc": "15억 5,000",
                  "spc1": "112", "spc2": "84.9", "flrInfo": "10/25", "bildNm": "101동"},
                 {"atclNo": "2", "tradTpNm": "매매", "prc": 110000, "spc1": "80", "spc2": "59.9"}]}},
             2: {"result": {"moreDataYn": "N", "list": [
                 {"atclNo": "3", "tradTpNm": "매매", "prc": 160000, "spc1": "112", "spc2": "84.9"}]}}}
    c = NaverLandClient(delay_sec=0)
    monkeypatch.setattr(c, "_articles_new", lambda *a: (_ for _ in ()).throw(NaverLandError("401")))
    monkeypatch.setattr(c.session, "get", lambda url, params=None, **k: Resp(pages[params["page"]]))
    arts = c.get_sale_articles("123", 83, 86)
    assert [a.article_no for a in arts] == ["1", "3"] and arts[0].price == 155000
