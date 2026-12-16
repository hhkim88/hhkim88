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


def fetch_ticker(ticker: str, start: str, end: str) -> pd.DataFrame:
    from pykrx import stock

    flows = stock.get_market_trading_value_by_date(start, end, ticker)  # 순매수 거래대금(원)
    flows = flows[list(INVESTOR_COLS)].rename(columns=INVESTOR_COLS)
    cap = stock.get_market_cap_by_date(start, end, ticker)[["종가", "시가총액", "거래대금", "상장주식수"]]
    cap.columns = ["close", "mcap", "value", "shares"]
    df = cap.join(flows, how="left")
    df["ticker"] = ticker
    return df.rename_axis("date").reset_index()


def fetch_universe(start: str, end: str, index_code: str = "1028") -> pd.DataFrame:
    """index_code 1028 = KOSPI200. 생존편향을 줄이려면 연도별 구성종목의 합집합을 쓴다."""
    from pykrx import stock

    tickers: set[str] = set()
    for year in range(int(start[:4]), int(end[:4]) + 1):
        tickers |= set(stock.get_index_portfolio_deposit_file(index_code, f"{year}0102"))

    CACHE.mkdir(exist_ok=True)
    frames = []
    for i, t in enumerate(sorted(tickers)):
        path = CACHE / f"{t}.parquet"
        if path.exists():
            frames.append(pd.read_parquet(path))
            continue
        try:
            df = fetch_ticker(t, start, end)
            df.to_parquet(path)
            frames.append(df)
        except Exception as exc:  # 상장폐지 등
            print(f"skip {t}: {exc}")
        time.sleep(0.5)  # KRX 호출 간격
        if i % 20 == 0:
            print(f"{i}/{len(tickers)}")

    panel = pd.concat(frames, ignore_index=True)
    mkt = stock.get_index_ohlcv(start, end, index_code)["종가"].rename("mkt_close")
    panel = panel.merge(mkt.rename_axis("date").reset_index(), on="date", how="left")
    panel.to_parquet(CACHE / "panel_raw.parquet")
    return panel


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="20180101")
    ap.add_argument("--end", default="20261130")
    a = ap.parse_args()
    print(fetch_universe(a.start, a.end).shape)
