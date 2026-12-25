"""공매도 금지 효과의 강건성: 일별 횡단면 기울기(Fama-MacBeth)를 금지/재개 시점 전후로 비교."""
import numpy as np
import pandas as pd
import statsmodels.api as sm

from .run_real import PANEL

EVENTS = {"2020-03-16 금지": ("2020-03-16", 1), "2021-05-03 재개": ("2021-05-03", -1),
          "2023-11-06 금지": ("2023-11-06", 1), "2025-03-31 재개": ("2025-03-31", -1)}


def daily_slopes(p: pd.DataFrame, y: str) -> pd.DataFrame:
    d = p.dropna(subset=[y])
    g = d.assign(xy=d["T"] * d[y], xx=d["T"] ** 2).groupby("date")
    b = g["xy"].sum() / g["xx"].sum()
    return pd.DataFrame({"b": b, "corr": b * g["T"].std() / g[y].std()})  # corr: 변동성 수준을 제거한 강도


def main() -> None:
    p = pd.read_parquet(PANEL)
    for y in ["y0", "y5_skip"]:
        s = daily_slopes(p, y)
        rows = {}
        for name, (d0, sign) in EVENTS.items():
            for win in (60, 120):
                i = s.index.searchsorted(pd.Timestamp(d0))
                w = s.iloc[max(0, i - win):i + win]
                post = (w.index >= d0).astype(float)
                for c in ["b", "corr"]:
                    r = sm.OLS(w[c].to_numpy(), sm.add_constant(post)).fit(cov_type="HAC", cov_kwds={"maxlags": 10})
                    rows.setdefault(f"{name} ±{win}일", {}).update({f"{c} 전": r.params[0], f"{c} 변화": r.params[1], f"{c} t": r.tvalues[1]})
        print(f"\n### {y}: 일별 기울기 변화 (가설: 금지 후 +, 재개 후 −)\n\n{pd.DataFrame(rows).T.round(3).to_markdown()}")
        print(f"\n연도별 평균 기울기·상관\n\n{s.groupby(s.index.year).mean().round(3).to_markdown()}")


if __name__ == "__main__":
    main()
