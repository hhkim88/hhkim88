"""외국인 수급이 '주도한 수급'인지 '받아준 수급'인지 구분하는 모델.

    python -m research.flow_elasticity.initiator

결과를 보기 전에 정한 설계
  표본 : 일자별 |외국인 순매수/시총| 이 중앙값 이상인 종목·일 (작은 수급은 방향 자체가 잡음)
  목표 : z = 외국인 매매방향 × 당일 횡단면 초과수익률 / 일간 변동성.  z 의 기대값이 크면 주도, 0 이하면 받아줌.
  입력 : 당일 '수급 구성'과 거래대금, 전일까지의 상태. 당일 수익률과 그로부터 계산된 값은 넣지 않는다.
         달력(만기일·정기변경) 정보도 넣지 않는다. 넣으면 외부 검증이 무의미해진다.
  학습 : 매년 직전까지(10거래일 간격)로 학습해 2021~2026 예측. 정기변경 day 0 은 학습에서 뺀다.
  평가 : A) 표본외 순위상관·분위별 z, 선형모형 및 단일 변수와 비교
         B) 외부 검증: 정기변경 당일 편입·편출 종목(받아준 수급)을 평상시 수급과 구분하는 AUC
         C) 실용성: 점수별 이후 수익률. 주 지표는 y5_skip 의 Q5−Q1 (양측), 나머지 기간은 보조
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from sklearn.metrics import roc_auc_score

from .data_krx import CACHE, load_raw
from .models import nw_t
from .reconstitution_data import EVENTS
from .run_real import EMBARGO, PANEL, TEST_YEARS, show

COMPOSITION = ["inst_side", "retail_side", "corp_side", "foreign_share"]
ACTIVITY = ["abs_flow", "participation", "vol_x", "buy"]
STATE = ["log_mcap", "illiq", "vol20", "retail_absorb", "same_streak", "prev_side", "mom4", "mom15"]
FEATURES = COMPOSITION + ACTIVITY + STATE
FLOWS = ["foreign", "inst", "retail", "corp"]


def build(panel: pd.DataFrame, raw: pd.DataFrame) -> pd.DataFrame:
    r = raw.sort_values(["ticker", "date"])[["date", "ticker", "value", "mcap"] + FLOWS].copy()
    g = r.groupby("ticker")
    r["vol_x"] = np.log(r["value"].where(r["value"] > 0) / g["value"].transform(lambda s: s.shift(1).rolling(20).mean()))
    r["prev_f"] = np.sign(g["foreign"].shift(1))
    d = panel.merge(r, on=["date", "ticker"], validate="one_to_one")
    s = np.sign(d["foreign"])
    d["s"] = s
    side = d[FLOWS].abs().sum(axis=1) / 2  # 순매수 합=순매도 합
    d["foreign_share"] = d["foreign"].abs() / side
    for k in ["inst", "retail", "corp"]:
        d[f"{k}_side"] = s * d[k] / side  # +면 외국인과 같은 편, −면 반대편. [-1, 1]
    d["abs_flow"] = np.log(d["T_raw"].abs())
    d["participation"] = d["foreign"].abs() / d["value"]
    d["buy"] = (s > 0).astype(int)
    d["same_streak"] = s * d["flow_streak"]  # 전일까지의 연속 매매와 같은 방향인가
    d["prev_side"] = s * d["prev_f"]
    d["mom4"] = s * (d["ret_5d"] - d["ret_1d"])  # 당일을 뺀 직전 4일
    d["mom15"] = s * (d["ret_20d"] - d["ret_5d"])
    d["z"] = s * d["y0"] / (d["vol20"] / np.sqrt(252) * 100)
    d = d[(s != 0) & (d["vol20"] > 0.02)]
    d = d[d["T_raw"].abs() >= d.groupby("date")["T_raw"].transform(lambda x: x.abs().median())]
    return d.replace([np.inf, -np.inf], np.nan).dropna(subset=FEATURES + ["z"]).reset_index(drop=True)


def walk_forward(d: pd.DataFrame, day0: set) -> tuple[pd.DataFrame, pd.Series]:
    days = np.sort(d["date"].unique())
    out, gain = [], []
    for yr in TEST_YEARS:
        cut = days[np.searchsorted(days, np.datetime64(f"{yr}-01-01")) - EMBARGO]
        tr = d[(d["date"] < cut) & ~d["date"].isin(day0)]
        te = d[d["date"].dt.year == yr].copy()
        y = tr["z"].clip(-4, 4)

        def lgb(cols):
            m = LGBMRegressor(n_estimators=300, learning_rate=0.03, num_leaves=31, min_child_samples=500,
                              subsample=0.7, subsample_freq=1, colsample_bytree=0.7, importance_type="gain",
                              random_state=0, verbose=-1).fit(tr[cols], y)
            te_hat = m.predict(te[cols])
            return te_hat, m

        te["AI"], m = lgb(FEATURES)
        gain.append(pd.Series(m.feature_importances_ / m.feature_importances_.sum(), FEATURES))
        te["AI(구성 제외)"], _ = lgb(ACTIVITY + STATE)
        mu, sd = tr[FEATURES].mean(), tr[FEATURES].std()
        A = lambda x: np.column_stack([np.ones(len(x)), ((x[FEATURES] - mu) / sd).clip(-3, 3)])
        te["선형"] = A(te) @ np.linalg.lstsq(A(tr), y, rcond=None)[0]
        out.append(te)
    return pd.concat(out, ignore_index=True), pd.concat(gain, axis=1).mean(axis=1).sort_values(ascending=False)


def q5(d: pd.DataFrame, c: str) -> pd.Series:
    return np.ceil(d.groupby("date")[c].rank(method="first", pct=True) * 5).astype(int)


def by_q(d: pd.DataFrame, c: str, v: pd.Series, lags: int = 10) -> pd.DataFrame:
    m = v.groupby([d["date"], q5(d, c)]).mean().unstack().dropna()
    rows = {f"Q{q}": nw_t(m[q], lags) for q in m} | {"Q5-Q1": nw_t(m[5] - m[1], lags)}
    return pd.DataFrame(rows, index=["평균", "t"]).T


def main() -> None:
    d = build(pd.read_parquet(PANEL), load_raw())
    ev = pd.read_parquet(EVENTS)
    o, gain = walk_forward(d, set(ev["day0"]))
    o.to_parquet(CACHE / "initiator_scores.parquet")
    print(f"표본 {len(d):,}, 표본외 {len(o):,} ({o.date.min():%Y-%m-%d} ~ {o.date.max():%Y-%m-%d})")

    # A) 표본외 구분력
    rows = {}
    for c, sg in [("AI", 1), ("선형", 1), ("AI(구성 제외)", 1), ("retail_side", -1), ("inst_side", 1),
                  ("abs_flow", 1), ("vol_x", 1), ("log_mcap", 1)]:
        x = o.assign(c=sg * o[c])
        ic = x.groupby("date")[["c", "z"]].apply(lambda g: g["c"].corr(g["z"], method="spearman"))
        m = by_q(x, "c", x["z"])
        rows[c] = dict(zip(["순위상관", "t(IC)"], nw_t(ic.dropna()))) | {
            "Q1 z": m.loc["Q1", "평균"], "Q5 z": m.loc["Q5", "평균"], "차이 t": m.loc["Q5-Q1", "t"]}
    show("A. 표본외 구분력 비교", pd.DataFrame(rows).T)
    a = o.assign(q=q5(o, "AI"), hit=(o["z"] > 0) * 100, sy=o["s"] * o["y0"])
    show("AI 점수 분위별 특성", a.groupby("q")[["AI", "z", "hit", "sy"] + COMPOSITION + ["vol_x", "participation"]].mean()
         .rename(columns={"hit": "같은 방향 %", "sy": "방향조정 당일수익 %"}))
    show("변수 중요도 (gain)", gain.head(10).to_frame("비중"))
    show("연도별 Q5−Q1 z", pd.DataFrame({yr: by_q(g, "AI", g["z"]).loc["Q5-Q1"] for yr, g in o.groupby(o.date.dt.year)}).T)

    # B) 외부 검증
    x = o.merge(ev[ev.change != 0].rename(columns={"day0": "date"}), on=["date", "ticker"], how="left")
    x["acc"] = (x["s"] * x["change"] == -1).astype(int)  # 패시브와 반대 방향 = 받아준 수급
    pos, neg = x[x["acc"] == 1], x[~x["date"].isin(ev["day0"])]
    # 정기변경 종목은 수급·거래대금이 유난히 크므로, 그 둘이 비슷한 평상시 관측과도 비교한다
    b = lambda z: (pd.cut(z["abs_flow"], np.arange(-6, 10, .5)).astype(str) + "|" + pd.cut(z["vol_x"], np.arange(-6, 8, .5)).astype(str))
    cnt = b(pos).value_counts()
    nb = b(neg)
    near = neg[nb.isin(cnt.index)]
    w = nb[near.index].map(cnt / nb.value_counts()).astype(float)
    pos_m = pos[b(pos).isin(nb.unique())]
    rows = {}
    for c, sg in [("AI", 1), ("선형", 1), ("AI(구성 제외)", 1), ("retail_side", -1), ("inst_side", 1)]:
        f = lambda n, wt: roc_auc_score(np.r_[np.ones(len(p_)), np.zeros(len(n))], -sg * np.r_[p_[c], n[c]], sample_weight=np.r_[np.ones(len(p_)), wt])
        p_ = pos
        r1 = f(neg, np.ones(len(neg)))
        p_ = pos_m
        r2 = f(near, w)
        rng, evs = np.random.default_rng(0), pos_m["date"].unique()
        bs = []
        for _ in range(200):
            p_ = pd.concat([pos_m[pos_m.date == e] for e in rng.choice(evs, len(evs))])
            bs.append(f(near, w))
        rows[c] = {"AUC(전체)": r1, "AUC(크기·거래대금 맞춤)": r2, "95% 하한": np.quantile(bs, .025), "상한": np.quantile(bs, .975),
                   "정기변경 평균점수": pos_m[c].mean(), "평상시(맞춤)": np.average(near[c], weights=w)}
    print(f"\n정기변경에서 외국인이 받아준 종목 {len(pos)} (맞춤 {len(pos_m)}), 이벤트 {pos.date.nunique()}개")
    show("B. 외부 검증: 받아준 수급 식별 AUC (0.5 = 무작위)", pd.DataFrame(rows).T)

    # C) 이후 수익률 (외국인 매매 방향으로 부호 조정)
    for y in ["y5_skip", "y1", "y5", "y20", "y60"]:
        k = o.dropna(subset=[y]).reset_index(drop=True)
        h = int(y[1:].split("_")[0])
        show(f"C. AI 점수별 이후 수익률 {y} (외국인 방향, %)", by_q(k, "AI", k["s"] * k[y], max(10, 2 * h)))
    # 장 마감 후에는 당일 수익률도 안다. 예상(점수)과 실제가 다를 때 정보가 있는가 → 단기반전을 통제한 회귀는 follow-up
    k = o.dropna(subset=["y5_skip"])
    sl = k.assign(a=np.where(k["z"] > 0, "실제 같은 방향", "실제 반대 방향"), q=q5(k, "AI"))
    m = (sl["s"] * sl["y5_skip"]).groupby([sl["date"], sl["a"]]).mean().unstack().dropna()
    show("C-보조. 당일 실제 방향별 y5_skip (외국인 방향, %)", pd.DataFrame({c: nw_t(m[c]) for c in m}, index=["평균", "t"]).T)


if __name__ == "__main__":
    main()
