"""추정기 3종.

1) baseline_ols   : G3 베이스라인. y ~ T + T×X + W, 일자 군집 표준오차.
2) fit_causal_forest : CausalForestDML 로 τ(X) 추정 (관측 교란 W 를 직교화).
3) event_iv       : 외생 수급 이벤트만으로 τ 를 식별(2SLS). 관측불가 정보가 있을 때의 기준점.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm
from econml.dml import CausalForestDML
from lightgbm import LGBMRegressor


def baseline_ols(df: pd.DataFrame, x_cols: list[str], w_cols: list[str]):
    X = pd.DataFrame({"T": df["T"]})
    for c in x_cols:
        X[f"T:{c}"] = df["T"] * df[c]
        X[c] = df[c]
    X = sm.add_constant(pd.concat([X, df[w_cols]], axis=1))
    return sm.OLS(df["y"], X).fit(cov_type="cluster", cov_kwds={"groups": df["date"].factorize()[0]})


def fit_causal_forest(df: pd.DataFrame, x_cols: list[str], w_cols: list[str], seed: int = 0):
    lgb = dict(n_estimators=300, learning_rate=0.05, num_leaves=31, min_child_samples=200, verbose=-1)
    cf = CausalForestDML(
        model_y=LGBMRegressor(**lgb), model_t=LGBMRegressor(**lgb),
        n_estimators=400, min_samples_leaf=200, max_depth=10,
        cv=3, random_state=seed,
    )
    cf.fit(df["y"].to_numpy(), df["T"].to_numpy(), X=df[x_cols].to_numpy(), W=df[w_cols].to_numpy())
    return cf


def event_iv(df: pd.DataFrame, w_cols: list[str], instrument: str = "shock"):
    """평균 τ 의 2SLS. 실데이터에선 instrument = 리밸런싱으로 예측된 기계적 수급."""
    Z = sm.add_constant(df[[instrument] + w_cols])
    first = sm.OLS(df["T"], Z).fit()
    df = df.assign(T_hat=first.fittedvalues)
    second = sm.OLS(df["y"], sm.add_constant(df[["T_hat"] + w_cols])).fit(
        cov_type="cluster", cov_kwds={"groups": df["date"].factorize()[0]})
    return first, second


def quintile_table(df: pd.DataFrame, tau_hat: np.ndarray, n: int = 5) -> pd.DataFrame:
    """τ̂ 분위별로 '순매수 상위 30% − 하위 30%' 의 사후 수익률 차이. 단조 증가하면 판별력 있음."""
    d = df.assign(tau_hat=tau_hat)
    d["q"] = d.groupby("date")["tau_hat"].transform(lambda s: pd.qcut(s.rank(method="first"), n, labels=False)) + 1

    def ls(g):
        hi, lo = g["T"].quantile(0.7), g["T"].quantile(0.3)
        return g.loc[g["T"] >= hi, "y"].mean() - g.loc[g["T"] <= lo, "y"].mean()

    daily = d.groupby(["q", "date"]).apply(ls).rename("ls").reset_index()
    out = daily.groupby("q")["ls"].agg(["mean", "std", "count"])
    out["t"] = out["mean"] / (out["std"] / np.sqrt(out["count"]))
    if "tau" in d:
        out["true_tau"] = d.groupby("q")["tau"].mean()
    out["tau_hat"] = d.groupby("q")["tau_hat"].mean()
    return out[[c for c in ["tau_hat", "true_tau", "mean", "t"] if c in out]]
