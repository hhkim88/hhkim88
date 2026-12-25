"""추정기 3종.

1) baseline_ols   : G3 베이스라인. y ~ T + T×X + W, Driscoll-Kraay 표준오차.
2) fit_causal_forest : CausalForestDML 로 τ(X) 추정 (관측 교란 W 를 직교화).
3) event_iv       : 외생 수급 이벤트만으로 τ 를 식별(2SLS). 관측불가 정보가 있을 때의 기준점.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm
from econml.dml import CausalForestDML
from lightgbm import LGBMRegressor


HAC_LAGS = 10  # 겹치는 5일 수익률의 자기상관을 덮는 시차


def _panel_ols(y: pd.Series, X: pd.DataFrame, dates: pd.Series, lags: int = HAC_LAGS):
    """Driscoll-Kraay 표준오차: 같은 날 종목 간 상관 + 날짜 간 자기상관(겹치는 수익률)을 허용."""
    o = np.argsort(dates.to_numpy(), kind="stable")
    t = pd.factorize(dates.to_numpy()[o])[0]
    return sm.OLS(y.iloc[o], sm.add_constant(X.iloc[o])).fit(
        cov_type="hac-groupsum", cov_kwds={"time": t, "maxlags": lags})


def baseline_ols(df, x_cols, w_cols, y: str = "y", interact: bool = True, lags: int = HAC_LAGS):
    """y ~ T + T×X + X + W. X 는 (short_ban 제외) 표준화·±3σ 절단하여 T 계수가 평균 상태의 효과가 되게 한다."""
    X = pd.DataFrame({"T": df["T"]})
    for c in x_cols:
        z = df[c] if c == "short_ban" else ((df[c] - df[c].mean()) / df[c].std()).clip(-3, 3)
        X[c] = z
        if interact:
            X[f"T:{c}"] = df["T"] * z
    return _panel_ols(df[y], pd.concat([X, df[w_cols]], axis=1), df["date"], lags)


def time_block_folds(dates: pd.Series, k: int = 3, embargo: int = 10):
    """연속 시간 블록 교차적합. 경계 앞뒤 embargo 거래일은 학습에서 제외해 겹치는 수익률 누수를 막는다."""
    t = pd.factorize(dates, sort=True)[0]
    edges = np.linspace(0, t.max() + 1, k + 1).astype(int)
    return [(np.where((t < a - embargo) | (t >= b + embargo))[0], np.where((t >= a) & (t < b))[0])
            for a, b in zip(edges[:-1], edges[1:])]


def fit_causal_forest(df, x_cols, w_cols, y: str = "y", seed: int = 0, n_estimators: int = 400):
    lgb = dict(n_estimators=200, learning_rate=0.05, num_leaves=31, min_child_samples=200,
               verbose=-1, random_state=seed)
    cf = CausalForestDML(
        model_y=LGBMRegressor(**lgb), model_t=LGBMRegressor(**lgb), n_estimators=n_estimators,
        min_samples_leaf=200, max_depth=10, max_samples=0.25, inference=False,
        cv=time_block_folds(df["date"]), random_state=seed)
    cf.fit(df[y].to_numpy(), df["T"].to_numpy(), X=df[x_cols].to_numpy(), W=df[w_cols].to_numpy())
    return cf


def event_iv(df, w_cols, instrument: str = "shock"):
    """평균 τ 의 2SLS. 실데이터에선 instrument = 리밸런싱으로 예측된 기계적 수급."""
    from statsmodels.sandbox.regression.gmm import IV2SLS

    X = sm.add_constant(df[["T"] + w_cols])
    Z = sm.add_constant(df[[instrument] + w_cols])
    return IV2SLS(df["y"], X, Z).fit()


def nw_t(s: pd.Series, lags: int = HAC_LAGS) -> tuple[float, float]:
    r = sm.OLS(s.to_numpy(), np.ones(len(s))).fit(cov_type="HAC", cov_kwds={"maxlags": lags})
    return float(r.params[0]), float(r.tvalues[0])


def daily_ls(df, score, n: int = 5, y: str = "y") -> pd.DataFrame:
    """일자 × 점수분위별 '순매수 상위 30% − 하위 30%' 사후수익률."""
    d = df[["date", "T", y]].assign(score=np.asarray(score)).dropna()
    d["q"] = np.ceil(d.groupby("date")["score"].rank(method="first", pct=True) * n).astype(int)
    d["r"] = d.groupby(["date", "q"])["T"].rank(pct=True)
    hi = d[d["r"] >= 0.7].groupby(["date", "q"])[y].mean().unstack()
    lo = d[d["r"] <= 0.3].groupby(["date", "q"])[y].mean().unstack()
    return (hi - lo).dropna()


def quintile_table(df, tau_hat, n: int = 5, y: str = "y") -> pd.DataFrame:
    """τ̂ 분위별 수급 롱숏. 마지막 행(상위−하위)이 판별력 검정이다."""
    ls = daily_ls(df, tau_hat, n, y)
    rows = {f"Q{q}": nw_t(ls[q]) for q in ls}
    rows[f"Q{n}-Q1"] = nw_t(ls[n] - ls[1])
    return pd.DataFrame(rows, index=["mean", "t"]).T


def quintile_slopes(df, score, n: int = 5, y: str = "y") -> pd.DataFrame:
    """τ̂ 분위별 실현 기울기(수급 1σ 당 수익률)와 분위 내 상관.

    롱숏 수익률은 τ × (분위 내 수급 격차) 라서 분위마다 수급 분산이 다르면 τ̂ 의 정확도를 재지 못한다.
    slope 는 τ̂ 자체의 검증, corr 는 수급·수익률의 단위 차이까지 없앤 동행 강도다.
    """
    d = df[["date", "T", y]].assign(score=np.asarray(score)).dropna()
    d["q"] = np.ceil(d.groupby("date")["score"].rank(method="first", pct=True) * n).astype(int)
    k = [d["date"], d["q"]]
    t = d["T"] - d["T"].groupby(k).transform("mean")
    r = d[y] - d[y].groupby(k).transform("mean")
    a = pd.DataFrame({"tr": t * r, "tt": t * t, "rr": r * r}).groupby(k).sum()
    slope = (a["tr"] / a["tt"]).unstack().dropna()
    corr = (a["tr"] / np.sqrt(a["tt"] * a["rr"])).unstack().dropna()
    sd = np.sqrt(a["tt"].groupby("q").mean() / (len(d) / len(slope) / n))
    rows = {f"Q{q}": (*nw_t(slope[q]), *nw_t(corr[q]), sd[q]) for q in slope}
    rows[f"Q{n}-Q1"] = (*nw_t(slope[n] - slope[1]), *nw_t(corr[n] - corr[1]), np.nan)
    return pd.DataFrame(rows, index=["slope", "slope_t", "corr", "corr_t", "수급 σ"]).T
