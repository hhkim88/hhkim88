"""원시 패널 → 분석용 (y, T, X, W).

y : t+1 ~ t+h 누적 시장초과수익률 (t일 종가 이후, 수급은 장 마감 후 확정되므로 look-ahead 없음)
T : t일 외국인 순매수 / 전일 시가총액 (bp), 일자별 횡단면 표준화
X : 효과 이질성 변수 (유동성, 공매도 레짐, 개인 흡수력, 변동성 ...)
W : 교란 통제 (과거수익률 = 수익률 추종, 과거 수급)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data_krx import short_ban_flag

X_COLS = ["log_mcap", "illiq", "short_ban", "retail_absorb", "vol20", "flow_streak"]
W_COLS = ["ret_1d", "ret_5d", "ret_20d", "foreign_5d", "inst_flow", "mkt_ret_5d"]


def _cs_z(s: pd.Series, dates: pd.Series) -> pd.Series:
    g = s.groupby(dates)
    return (s - g.transform("mean")) / g.transform("std")


def _rolling_state(d: pd.DataFrame) -> pd.DataFrame:
    d = d.copy()
    d["amihud20"] = d["amihud"].rolling(20).mean()
    # 개인 흡수력: 60일 기준 외국인 순매수 1단위를 개인이 얼마나 반대로 받아주는가 (회귀계수의 부호 반전)
    d["retail_absorb"] = -d["retail_flow"].rolling(60).cov(d["foreign_flow"]) / d["foreign_flow"].rolling(60).var()
    # 연속 순매수(+)/순매도(-) 일수
    sign = np.sign(d["foreign_flow"]).fillna(0)
    run = sign.groupby((sign != sign.shift()).cumsum()).cumcount() + 1
    d["flow_streak"] = run * sign
    return d


def build_panel(raw: pd.DataFrame, horizon: int = 5) -> pd.DataFrame:
    df = raw.sort_values(["ticker", "date"]).copy()
    df["date"] = pd.to_datetime(df["date"])
    g = df.groupby("ticker", group_keys=False)

    df["ret"] = g["close"].pct_change()
    df["mkt_ret"] = df.groupby("ticker")["mkt_close"].pct_change()
    df["xret"] = df["ret"] - df["mkt_ret"]
    lag_cap = g["mcap"].shift(1)

    for k in ["foreign", "inst", "retail", "corp"]:
        df[f"{k}_flow"] = df[k] / lag_cap * 1e4  # bp of mcap

    # 결과변수: t+1..t+h 누적 초과수익률(%)
    fwd = g["xret"].transform(lambda s: s[::-1].rolling(horizon).sum()[::-1].shift(-1))
    df["y"] = fwd * 100

    # 처리변수
    df["T"] = _cs_z(df["foreign_flow"], df["date"])

    # 상태변수 X
    df["log_mcap"] = np.log(lag_cap)
    df["amihud"] = (df["ret"].abs() / df["value"].replace(0, np.nan)) * 1e9
    df["vol20"] = g["ret"].transform(lambda s: s.rolling(20).std()) * np.sqrt(252)
    df = df.groupby("ticker", group_keys=False).apply(_rolling_state)
    g = df.groupby("ticker", group_keys=False)
    df["illiq"] = _cs_z(np.log1p(df["amihud20"]), df["date"])
    df["short_ban"] = short_ban_flag(pd.DatetimeIndex(df["date"])).values

    # 통제변수 W
    df["ret_1d"] = df["xret"] * 100
    df["ret_5d"] = g["xret"].transform(lambda s: s.rolling(5).sum()) * 100
    df["ret_20d"] = g["xret"].transform(lambda s: s.rolling(20).sum()) * 100
    df["foreign_5d"] = g["foreign_flow"].transform(lambda s: s.shift(1).rolling(5).sum())
    df["mkt_ret_5d"] = g["mkt_ret"].transform(lambda s: s.rolling(5).sum()) * 100

    keep = ["date", "ticker", "y", "T"] + X_COLS + W_COLS
    return df[keep].replace([np.inf, -np.inf], np.nan).dropna().reset_index(drop=True)
