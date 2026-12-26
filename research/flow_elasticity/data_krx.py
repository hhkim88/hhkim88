"""KRX 실데이터 수집: KOSPI200 종목의 투자자별 일간 순매수, 시가총액, 가격.

pykrx 는 data.krx.co.kr 을 호출하므로 해당 호스트 접속이 가능한 환경에서 실행해야 한다.
결과는 parquet 로 캐시하고, features.build_panel() 이 같은 스키마를 읽는다.

    python -m research.flow_elasticity.data_krx --start 20180101 --end 20261130
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import pandas as pd

CACHE = Path(__file__).parent / "data"

# KOSPI200 기준 공매도 금지 기간. 2021-05-03 에 KOSPI200·KOSDAQ150 부분 재개됨.
SHORT_BAN_PERIODS = [
    ("2020-03-16", "2021-05-02"),
    ("2023-11-06", "2025-03-30"),
]

INVESTOR_COLS = {"기관합계": "inst", "기타법인": "corp", "개인": "retail", "외국인합계": "foreign"}


def short_ban_flag(dates: pd.DatetimeIndex) -> pd.Series:
    flag = pd.Series(0, index=dates, dtype=int)
    for s, e in SHORT_BAN_PERIODS:
        flag[(dates >= s) & (dates <= e)] = 1
    return flag


def _polite(label: str, fn, pause: float = 0.4):
    """재시도 4회(점증 대기). 그래도 실패하면 예외를 올려 수집을 멈춘다 (서버를 계속 두드리지 않는다)."""
    for wait in (4, 15, 60, 180, None):
        try:
            out = fn()
            time.sleep(pause)
            return out
        except Exception as exc:
            print(f"{label}: {type(exc).__name__} {str(exc)[:120]}", flush=True)
            if wait is None:
                raise
            time.sleep(wait)


def fetch_membership(start: str, end: str, index_code: str = "1028") -> pd.DataFrame:
    """반기별(1월·7월) 구성종목. 휴장일이면 KRX 가 빈 목록을 주므로 다음 날로 넘어간다."""
    from pykrx import stock

    rows = []
    for d0 in pd.date_range(start, end, freq="6MS"):
        for d in pd.date_range(d0, periods=10):
            names = _polite("membership", lambda: stock.get_index_portfolio_deposit_file(index_code, d.strftime("%Y%m%d")))
            if len(names):
                rows += [(d, t) for t in names]
                break
        else:
            raise RuntimeError(f"구성종목 조회 실패: {d0:%Y-%m}")
    return pd.DataFrame(rows, columns=["asof", "ticker"])


def fetch_index(start: str, end: str, index_code: str = "1028") -> pd.DataFrame:
    """KOSPI200 종가. 거래일 달력으로도 쓴다."""
    from pykrx import stock

    path = CACHE / "index.parquet"
    if not path.exists():
        idx = _polite("index", lambda: stock.get_index_ohlcv(start, end, index_code))["종가"].rename("mkt_close")
        idx.rename_axis("date").reset_index().to_parquet(path)
    return pd.read_parquet(path)


def fetch_prices(start: str, end: str) -> None:
    """거래일마다 전 종목 시세를 한 번에 받아 월별로 저장. ret_pct 는 KRX 등락률(기준가 대비)이라 액면분할이 조정돼 있다."""
    from pykrx.website.krx.market.core import 전종목시세

    keep = set(pd.read_parquet(CACHE / "membership.parquet")["ticker"])
    cols = {"TDD_CLSPRC": "close", "FLUC_RT": "ret_pct", "MKTCAP": "mcap",
            "ACC_TRDVAL": "value", "LIST_SHRS": "shares"}
    dates = fetch_index(start, end)["date"]
    for month, ds in dates.groupby(dates.dt.strftime("%Y%m")):
        path = CACHE / f"price_{month}.parquet"
        if path.exists():
            continue
        frames = []
        for d in ds:
            r = _polite(f"price {d:%Y%m%d}", lambda: 전종목시세().fetch(d.strftime("%Y%m%d"), "STK"))
            r = r[r["ISU_SRT_CD"].isin(keep)]
            x = r[list(cols)].rename(columns=cols).apply(
                lambda c: pd.to_numeric(c.str.replace(",", ""), errors="coerce"))
            x.insert(0, "ticker", r["ISU_SRT_CD"])
            x.insert(0, "date", d)
            frames.append(x)
        pd.concat(frames, ignore_index=True).to_parquet(path)
        print(f"price {month} done", flush=True)


def fetch_flows(start: str, end: str) -> None:
    """종목별 투자자 순매수 거래대금(원)."""
    from pykrx import stock

    tickers = sorted(pd.read_parquet(CACHE / "membership.parquet")["ticker"].unique())

    def one(t):
        f = stock.get_market_trading_value_by_date(start, end, t)
        if f.empty:  # pykrx 는 HTTP 오류를 빈 표로 바꿔 버리므로 오류로 취급한다
            raise ValueError("수급 없음")
        return f

    for i, t in enumerate(tickers):
        path = CACHE / f"flow_{t}.parquet"
        if path.exists():
            continue
        f = _polite(f"flow {t}", lambda: one(t))[list(INVESTOR_COLS)].rename(columns=INVESTOR_COLS)
        f.assign(ticker=t).rename_axis("date").reset_index().to_parquet(path)
        if i % 20 == 0:
            print(f"flow {i}/{len(tickers)}", flush=True)


def load_raw() -> pd.DataFrame:
    """캐시를 합치고 지수 종가와 '그 시점에 KOSPI200 이었는지'(in_index)를 붙인다."""
    px = pd.concat([pd.read_parquet(p) for p in sorted(CACHE.glob("price_*.parquet"))], ignore_index=True)
    fl = pd.concat([pd.read_parquet(p) for p in sorted(CACHE.glob("flow_*.parquet"))], ignore_index=True)
    for x in (px, fl):
        x["date"] = x["date"].astype("datetime64[ns]")
    panel = px.merge(fl, on=["date", "ticker"], how="left", validate="one_to_one")
    idx = pd.read_parquet(CACHE / "index.parquet").astype({"date": "datetime64[ns]"})
    mem = pd.read_parquet(CACHE / "membership.parquet").astype({"asof": "datetime64[ns]"})
    panel = panel.merge(idx, on="date", how="left")
    snaps = pd.DataFrame({"asof": sorted(mem["asof"].unique())}).astype({"asof": "datetime64[ns]"})
    panel = pd.merge_asof(panel.sort_values("date"), snaps, left_on="date", right_on="asof")
    panel = panel.merge(mem.drop_duplicates().assign(in_index=True), on=["asof", "ticker"], how="left")
    panel["in_index"] = panel["in_index"].eq(True)
    return panel.sort_values(["ticker", "date"]).reset_index(drop=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="20180101")
    ap.add_argument("--end", default="20261130")
    ap.add_argument("--what", choices=["all", "price", "flow"], default="all")
    a = ap.parse_args()
    CACHE.mkdir(exist_ok=True)
    mpath = CACHE / "membership.parquet"
    if not mpath.exists():
        fetch_membership(a.start, a.end).to_parquet(mpath)
    if a.what in ("all", "price"):
        fetch_prices(a.start, a.end)
    if a.what in ("all", "flow"):
        fetch_flows(a.start, a.end)
