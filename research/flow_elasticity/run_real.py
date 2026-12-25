"""실데이터 분석. 단계별로 나눠 실행할 수 있다.

    python -m research.flow_elasticity.run_real panel        # 원시 → panel.parquet
    python -m research.flow_elasticity.run_real ols          # 기간별 평균효과, 상태 교호작용
    python -m research.flow_elasticity.run_real cf 2023      # 2023년 직전까지 학습 → 2023년 τ̂ (연도별 병렬 가능)
    python -m research.flow_elasticity.run_real eval         # walk-forward τ̂ 의 표본외 판별력
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from .data_krx import CACHE, load_raw
from .features import HORIZONS, W_COLS, X_COLS, build_panel
from .models import baseline_ols, daily_ls, fit_causal_forest, nw_t, quintile_table

PANEL = CACHE / "panel.parquet"
TEST_YEARS = range(2021, 2027)
EMBARGO = 10  # 학습 끝 ~ 검증 시작 사이 거래일


def show(title: str, df: pd.DataFrame) -> None:
    print(f"\n### {title}\n\n{df.round(3).to_markdown()}")


def ols() -> None:
    p = pd.read_parquet(PANEL)
    print(f"{len(p):,} 관측, {p.ticker.nunique()} 종목, {p.date.min():%Y-%m-%d} ~ {p.date.max():%Y-%m-%d}")
    rows = {}
    w0 = [c for c in W_COLS if c not in ("ret_1d", "ret_5d", "ret_20d")]  # 당일 수익률은 y0 과 같은 변수
    for y in ["y0"] + [f"y{h}" for h in HORIZONS] + ["y5_skip"]:
        d = p.dropna(subset=[y])
        lags = max(10, 2 * int(y[1:].split("_")[0]))
        a = baseline_ols(d, [], [], y, lags=lags)
        b = baseline_ols(d, X_COLS, w0 if y == "y0" else W_COLS, y, interact=False, lags=lags)
        rows[y] = {"통제 없음": a.params["T"], "t ": a.tvalues["T"], "통제": b.params["T"], "t": b.tvalues["T"]}
    show("외국인 순매수 1σ 의 효과 (%, 횡단면 초과수익)", pd.DataFrame(rows).T)
    for y in ["y5", "y5_skip"]:
        r = baseline_ols(p.dropna(subset=[y]), X_COLS, W_COLS, y)
        k = ["T"] + [f"T:{x}" for x in X_COLS]
        show(f"상태 교호작용, {y}", pd.DataFrame({"계수": r.params[k], "t": r.tvalues[k], "p": r.pvalues[k]}))


def cf(year: int, y: str = "y5") -> None:
    p = pd.read_parquet(PANEL)
    days = np.sort(p["date"].unique())
    cut = days[np.searchsorted(days, np.datetime64(f"{year}-01-01")) - EMBARGO]
    tr = p[p["date"] < cut].dropna(subset=[y]).reset_index(drop=True)
    te = p[p["date"].dt.year == year]
    m = fit_causal_forest(tr, X_COLS, W_COLS, y)
    te[["date", "ticker"]].assign(tau=m.effect(te[X_COLS].to_numpy()).ravel()).to_parquet(CACHE / f"tau_{year}.parquet")
    imp = dict(zip(X_COLS, m.feature_importances_.round(3).tolist()))
    print(f"{year}: train {len(tr):,} test {len(te):,} importance {imp}")


def evaluate() -> None:
    p = pd.read_parquet(PANEL)
    t = pd.concat([pd.read_parquet(CACHE / f"tau_{y}.parquet") for y in TEST_YEARS])
    d = p.merge(t, on=["date", "ticker"], validate="one_to_one")
    print(f"표본외 {len(d):,} 관측, {d.date.min():%Y-%m-%d} ~ {d.date.max():%Y-%m-%d}")
    for y in ["y5", "y5_skip"]:
        show(f"τ̂ 분위별 수급 롱숏, {y} (%)", quintile_table(d, d["tau"], y=y))
    s = daily_ls(d, d["tau"], y="y5_skip")
    spread = s[5] - s[1]
    show("연도별 Q5−Q1 (y5_skip)", pd.DataFrame(
        {yr: nw_t(g) for yr, g in spread.groupby(spread.index.year)}, index=["mean", "t"]).T)
    # 비교 기준: ML 없이 상태변수 하나로만 정렬했을 때
    show("단일 변수 정렬 Q5−Q1 (y5_skip)", pd.DataFrame(
        {c: quintile_table(d, d[c], y="y5_skip").loc["Q5-Q1"] for c in X_COLS if c != "short_ban"}).T)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "panel":
        x = build_panel(load_raw())
        x.to_parquet(PANEL)
        print(x.shape, x.isna().sum()[lambda s: s > 0].to_dict())
        print(x.describe().T.round(2).to_string())
    elif cmd == "ols":
        ols()
    elif cmd == "cf":
        cf(int(sys.argv[2]))
    elif cmd == "eval":
        evaluate()
