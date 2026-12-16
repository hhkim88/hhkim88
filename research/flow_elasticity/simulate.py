"""정답 τ(X)를 아는 합성 패널. features.build_panel() 출력과 같은 컬럼을 만든다.

데이터 생성 과정 (한국 시장의 정형화된 사실을 반영):
  τ(X) = 0.10 + 0.12·illiq⁺ + 0.10·short_ban − 0.08·retail_absorb + 0.03·|streak|/10
  T    = 0.35·ret_5d + 0.25·news + (hidden_info) + u          # 수익률 추종 + 정보 매매
  y    = τ(X)·T − 0.15·ret_5d + 0.30·news + κ·hidden_info + e  # 단기 반전 + 정보의 영구효과

news 는 관측 가능한 정보(예: 빅카인즈 뉴스 강도)이고 W 로 통제할 수 있다.
hidden_info 는 관측 불가 사적정보다. κ>0 이면 어떤 관측기반 ML 도 τ 를 과대추정하므로
지수 리밸런싱 같은 외생 수급 충격(G2)이 필요하다. 이를 is_event / T_event 로 흉내 낸다.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .features import W_COLS, X_COLS


def true_tau(df: pd.DataFrame) -> np.ndarray:
    return (
        0.10
        + 0.12 * np.clip(df["illiq"], 0, None)
        + 0.10 * df["short_ban"]
        - 0.08 * df["retail_absorb"]
        + 0.03 * df["flow_streak"].abs() / 10
    ).to_numpy()


def simulate(n_stocks: int = 150, n_days: int = 600, kappa: float = 0.0,
             event_rate: float = 0.01, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    N = n_stocks * n_days
    dates = pd.bdate_range("2022-01-03", periods=n_days)
    d = pd.DataFrame({
        "date": np.tile(dates, n_stocks),
        "ticker": np.repeat([f"S{i:03d}" for i in range(n_stocks)], n_days),
    })
    size = np.repeat(rng.normal(0, 1, n_stocks), n_days)
    d["log_mcap"] = 27 + 1.2 * size
    d["illiq"] = -0.7 * size + 0.7 * rng.normal(0, 1, N)
    ban_days = (dates >= "2023-11-06") & (dates <= "2025-03-30")
    d["short_ban"] = np.tile(ban_days.astype(int), n_stocks)
    # 개인 흡수력: 종목 고유 + 느린 시계열 변동
    d["retail_absorb"] = (np.repeat(rng.normal(0, 0.7, n_stocks), n_days)
                          + 0.5 * np.sin(np.tile(np.arange(n_days), n_stocks) / 60 + size.round()))
    d["vol20"] = 0.25 + 0.05 * d["illiq"] + 0.03 * rng.normal(0, 1, N)
    d["flow_streak"] = rng.integers(-15, 16, N)

    d["ret_1d"] = rng.normal(0, 1.8, N)
    d["ret_5d"] = 0.45 * d["ret_1d"] + rng.normal(0, 3.5, N)
    d["ret_20d"] = 0.5 * d["ret_5d"] + rng.normal(0, 6, N)
    d["foreign_5d"] = rng.normal(0, 1, N)
    d["inst_flow"] = rng.normal(0, 1, N)
    d["mkt_ret_5d"] = np.tile(rng.normal(0, 2, n_days), n_stocks)
    news = rng.normal(0, 1, N)
    hidden = rng.normal(0, 1, N)

    # 외생 수급 이벤트(지수 편출입·연기금 리밸런싱): 정보와 무관한 큰 수급
    d["is_event"] = (rng.random(N) < event_rate).astype(int)
    shock = d["is_event"] * rng.choice([-3.0, 3.0], N)

    T = 0.35 * d["ret_5d"] / 3.5 + 0.25 * news + 0.5 * hidden * (kappa > 0) + rng.normal(0, 1, N) + shock
    d["T"] = T
    d["tau"] = true_tau(d)
    e = rng.normal(0, 4.0, N)
    d["y"] = d["tau"] * T - 0.15 * d["ret_5d"] + 0.30 * news + kappa * hidden + e
    d["news"] = news  # 실데이터의 뉴스 강도 변수에 해당 (관측 가능)
    d["shock"] = shock  # 도구변수: 이벤트 수급의 방향·크기 (실데이터에선 지수 비중 변화로 예측)
    return d[["date", "ticker", "y", "T", "tau", "news", "is_event", "shock"] + X_COLS + W_COLS]
