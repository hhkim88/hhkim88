"""특정 날짜의 외국인 수급을 주도/중간/받아줌으로 판정한다. 그 날짜 10거래일 전까지의 자료로만 학습한다.

    python -m research.flow_elasticity.initiator_score 2026-11-30

장 마감 후의 사후 진단용이다. 이후 수익률을 예측하지 못한다 (results_initiator.md C 절).
"""
import sys

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor

from .data_krx import CACHE, load_raw
from .initiator import FEATURES, build
from .reconstitution_data import EVENTS
from .run_real import EMBARGO, PANEL

LEAD, TAKE = 0.5, 0.0  # 점수 z: 외국인 방향으로 일간 변동성의 몇 배 움직일 것으로 보이는가


def label(s: pd.Series) -> pd.Series:
    return pd.Series(np.select([s >= LEAD, s <= TAKE], ["주도", "받아줌"], "중간"), index=s.index)


def score(day: str) -> pd.DataFrame:
    d = build(pd.read_parquet(PANEL), load_raw())
    days = np.sort(d["date"].unique())
    i = np.searchsorted(days, np.datetime64(day))
    if i >= len(days) or days[i] != np.datetime64(day):
        raise SystemExit(f"{day}: 자료 없음 (마지막 {pd.Timestamp(days[-1]):%Y-%m-%d})")
    tr = d[(d["date"] < days[i - EMBARGO]) & ~d["date"].isin(pd.read_parquet(EVENTS)["day0"])]
    m = LGBMRegressor(n_estimators=300, learning_rate=0.03, num_leaves=31, min_child_samples=500, subsample=0.7,
                      subsample_freq=1, colsample_bytree=0.7, random_state=0, verbose=-1).fit(tr[FEATURES], tr["z"].clip(-4, 4))
    x = d[d["date"] == day].copy()
    x["점수"] = m.predict(x[FEATURES])
    x["판정"] = label(x["점수"])
    x["외국인"] = np.where(x["s"] > 0, "순매수", "순매도")
    x["시총대비%"] = x["T_raw"] / 100
    return x.rename(columns={"inst_side": "기관(같은편+)", "retail_side": "개인(같은편+)", "y0": "당일초과수익%"})[
        ["ticker", "외국인", "시총대비%", "판정", "점수", "기관(같은편+)", "개인(같은편+)", "당일초과수익%"]].sort_values("점수", ascending=False)


def main() -> None:
    if len(sys.argv) > 1:
        t = score(sys.argv[1])
        print(t.round(2).to_string(index=False))
        print(t["판정"].value_counts().to_string())
        return
    o = pd.read_parquet(CACHE / "initiator_scores.parquet")  # 인자가 없으면 판정 기준의 표본외 성적
    g = o.assign(판정=label(o["AI"]), hit=(o["z"] > 0) * 100, r=o["s"] * o["y0"], f=o["s"] * o["y5_skip"]).groupby("판정")
    print(g.agg(비중=("hit", "size"), 같은방향=("hit", "mean"), 방향조정_당일수익=("r", "mean"), 방향조정_이후5일=("f", "mean"))
          .assign(비중=lambda x: x["비중"] / x["비중"].sum() * 100).round(2).to_markdown())


if __name__ == "__main__":
    main()
