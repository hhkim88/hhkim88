"""원시 패널 → 분석용 (y, T, X, W).

y{h}     : t+1 ~ t+h 누적수익률(%), 일자별 횡단면 평균 차감. 예측력 측정용.
y5_skip  : t+2 ~ t+6 누적수익률. 수급은 t일 장 마감 후 확정되므로 t일 종가 매매는 불가능하다.
           실제 매매 가능성을 볼 때는 이 값을 쓴다 (t+1 종가 진입).
T : t일 외국인 순매수 / 전일 시가총액, 일자별 1·99% 윈저라이즈 후 횡단면 표준화
X : 효과 이질성 변수. 처리변수 T 를 통제하지 않도록 모두 t-1 까지의 정보만 쓴다 (short_ban 제외)
W : 교란 통제 (당일 포함 과거수익률 = 수익률 추종, 과거 수급)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data_krx import short_ban_flag

X_COLS = ["log_mcap", "illiq", "short_ban", "retail_absorb", "vol20", "flow_streak"]
W_COLS = ["ret_1d", "ret_5d", "ret_20d", "foreign_5d", "inst_flow", "mkt_ret_5d"]
HORIZONS = (1, 5, 20, 60)
FLOWS = ["foreign", "inst", "retail", "corp"]


def _cs_z(s: pd.Series, dates: pd.Series) -> pd.Series:
    g = s.groupby(dates)
    return (s - g.transform("mean")) / g.transform("std")


def _per_ticker(d: pd.DataFrame) -> pd.DataFrame:
    d = d.sort_values("date").copy()
    halted = d["value"].fillna(0) == 0
    d["ret"] = d["ret_pct"] / 100
    d["mkt_ret"] = d["mkt_close"].pct_change()
    xret = d["ret"] - d["mkt_ret"]
    lag_cap = d["mcap"].shift(1)
    for k in FLOWS:
        f = d[k].where(~halted, 0.0)  # 거래정지일은 KRX 가 수급 행을 주지 않는다
        d[f"{k}_flow"] = f / lag_cap * 1e4  # bp of mcap
    d["T_raw"] = d["foreign_flow"].where(~halted)

    # 결과변수 (raw 수익률 합, 횡단면 차감은 build_panel 에서)
    d["y0"] = d["ret"] * 100
    for h in HORIZONS:
        d[f"y{h}"] = d["ret"].rolling(h).sum().shift(-h) * 100
    d["y5_skip"] = d["ret"].rolling(5).sum().shift(-6) * 100

    # 상태변수 X: 전부 t-1 까지
    f, r = d["foreign_flow"], d["retail_flow"]
    d["log_mcap"] = np.log(lag_cap)
    d["amihud20"] = (d["ret"].abs() / d["value"].where(~halted) * 1e9).rolling(20, min_periods=10).mean().shift(1)
    d["vol20"] = d["ret"].rolling(20).std().shift(1) * np.sqrt(252)
    # 개인 흡수력: 외국인 순매수 1단위를 개인이 반대로 받아주는 정도 (60일 회귀계수의 부호 반전)
    d["retail_absorb"] = (-r.rolling(60).cov(f) / f.rolling(60).var()).shift(1)
    sign = np.sign(f).fillna(0)
    run = sign.groupby((sign != sign.shift()).cumsum()).cumcount() + 1
    d["flow_streak"] = (run * sign).shift(1)

    # 통제변수 W
    d["ret_1d"] = xret * 100
    d["ret_5d"] = xret.rolling(5).sum() * 100
    d["ret_20d"] = xret.rolling(20).sum() * 100
    d["foreign_5d"] = f.shift(1).rolling(5).sum()
    d["mkt_ret_5d"] = d["mkt_ret"].rolling(5).sum() * 100
    return d


def build_panel(raw: pd.DataFrame) -> pd.DataFrame:
    """raw = data_krx.load_raw(). y 는 결측을 남겨두므로 모형별로 dropna 한다."""
    df = pd.concat([_per_ticker(d) for _, d in raw.groupby("ticker")], ignore_index=True)
    df = df.replace([np.inf, -np.inf], np.nan)
    df = df[df["in_index"] & df["T_raw"].notna()].copy()  # 그 시점의 KOSPI200 만

    by = df.groupby("date")["T_raw"]
    df["T"] = _cs_z(df["T_raw"].clip(by.transform(lambda s: s.quantile(0.01)),
                                     by.transform(lambda s: s.quantile(0.99))), df["date"])
    df["illiq"] = _cs_z(np.log1p(df["amihud20"]), df["date"])
    df["short_ban"] = short_ban_flag(pd.DatetimeIndex(df["date"])).to_numpy()
    y_cols = ["y0"] + [f"y{h}" for h in HORIZONS] + ["y5_skip"]
    for c in y_cols:
        df[c] -= df.groupby("date")[c].transform("mean")
    df = df.dropna(subset=["T"] + X_COLS + W_COLS)
    return df[["date", "ticker", "T", "T_raw"] + y_cols + X_COLS + W_COLS].reset_index(drop=True)
