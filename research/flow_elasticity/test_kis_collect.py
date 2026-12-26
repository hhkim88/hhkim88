"""네트워크 없이 수집기 검증: 구간 분할, 이어받기, 재시도, 키 비노출."""
import pandas as pd
import pytest

from . import kis_collect as k


class Resp:
    def __init__(self, j): self.j = j
    def json(self): return self.j


@pytest.fixture
def fake(monkeypatch, tmp_path):
    calls, state = [], {"limited": 0}

    class S:
        def post(self, *a, **kw): return Resp({"access_token": "TOK"})

        def get(self, url, params, headers, timeout):
            assert "/quotations/" in url
            calls.append(params)
            if params["FID_INPUT_ISCD"] == "000009":
                return Resp({"rt_cd": "1", "msg_cd": "X", "msg1": "없는 종목"})
            if len(calls) == 2 and not state["limited"]:
                state["limited"] = 1
                return Resp({"rt_cd": "1", "msg_cd": "EGW00201", "msg1": "초당 거래건수 초과"})
            zero = {"stck_bsop_date": "0", "total_shnu_qty": "0", "total_seln_qty": "0"}
            if params["FID_INPUT_ISCD"] == "000003" and params["FID_INPUT_DATE_1"] > "20210101":  # 상장폐지
                return Resp({"rt_cd": "0", "output2": [zero]})
            if params["FID_INPUT_ISCD"] == "000004":  # 전 구간 자료 없음
                return Resp({"rt_cd": "0", "output2": [zero]})
            days = pd.bdate_range(params["FID_INPUT_DATE_1"], params["FID_INPUT_DATE_2"])
            assert len(days) <= 100
            days = days[days >= "2020-01-01"]  # 그 이전은 제공되지 않는 상황
            return Resp({"rt_cd": "0", "output2": [
                {"stck_bsop_date": f"{x:%Y%m%d}", "total_shnu_qty": "10", "total_seln_qty": "7"} for x in days[::-1]]})

    monkeypatch.setattr(k.requests, "Session", S)
    monkeypatch.setattr(k.time, "sleep", lambda s: None)
    monkeypatch.setenv("KIS_APP_KEY", "SECRETKEY")
    monkeypatch.setenv("KIS_APP_SECRET", "SECRETVAL")
    for n, v in {"HERE": tmp_path, "PARTS": tmp_path / "p", "OUT": tmp_path / "o.parquet"}.items():
        monkeypatch.setattr(k, n, v)
    (tmp_path / "kis_tickers.txt").write_text("000001\n000009\n000002\n000003\n000004\n")
    monkeypatch.setattr(k.sys, "argv", ["x"])
    return calls


def test_collect(fake, capsys):
    k.main()
    out = pd.read_parquet(k.OUT)
    want = pd.bdate_range("2020-01-01", "2026-11-30")
    for t in ("000001", "000002"):
        assert list(out.loc[out.ticker == t, "date"]) == list(want)
    gone = out.loc[out.ticker == "000003", "date"]
    assert len(gone) > 200 and gone.min() == want[0] and gone.max() < pd.Timestamp("2021-06-30")
    assert "000004" not in set(out.ticker)
    n = len(fake)
    k.main()  # 이어받기: 받은 종목은 다시 조회하지 않는다
    assert {c["FID_INPUT_ISCD"] for c in fake[n:]} == {"005930", "000009"}
    text = "".join(capsys.readouterr())
    assert "SECRET" not in text and "TOK" not in text and "건너뜀 000009" in text and "자료 없음 000004" in text
