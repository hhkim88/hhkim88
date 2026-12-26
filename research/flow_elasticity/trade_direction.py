"""체결 방향(OI)으로 주도/받아줌을 다시 정의하고, 이후 수익률 정보가 있는지 검증한다.

    python -m research.flow_elasticity.trade_direction label|future|ml

결과를 보기 전에 정한 설계
  OI   : (매수 체결량 − 매도 체결량) / 합계, 일자별 횡단면 평균 차감. 종목 전체의 값이며 외국인만의 체결이 아니다.
  L    : 외국인 매매방향 × OI. 클수록 외국인이 가격을 민 쪽(주도), 음수면 반대편(받아줌). 주가를 쓰지 않는다.
  label : 1) 기존 AI 점수가 L 과 맞는가 (당일 주가를 통제한 뒤에도)  2) L 로 다시 학습하면 단순 방법보다 나은가
  future: 주 지표 = L 분위별 외국인 방향 y5_skip 의 Q5−Q1 (양측). 다른 기간과 회귀는 보조.
  ml    : 장 마감 후 아는 모든 정보로 y5_skip 을 예측하는 LightGBM 을 매년 walk-forward.
          체결 방향을 넣은 모델과 뺀 모델의 상·하위 10% 롱숏을 비교. 주 지표 = 넣은 모델의 롱숏 t, 그리고 둘의 차이.
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor

from .data_krx import CACHE, load_raw
from .initiator import FEATURES, by_q
from .initiator_checks import fmb
from .initiator_score import label as verdict
from .models import nw_t
from .reconstitution_data import EVENTS
from .run_real import EMBARGO, PANEL, TEST_YEARS, show

KIS = CACHE / "kis_volume.parquet"


def load_oi() -> pd.DataFrame:
    v = pd.read_parquet(KIS).astype({"date": "datetime64[ns]"}).sort_values(["ticker", "date"])
    n = v["buy_qty"] + v["sell_qty"]
    v["oi_raw"] = ((v["buy_qty"] - v["sell_qty"]) / n.where(n > 0))
    return v[["date", "ticker", "oi_raw"]]


def daily_ic(d: pd.DataFrame, a: str, b: str):
    return nw_t(d.groupby("date")[[a, b]].apply(lambda g: g[a].corr(g[b], method="spearman")).dropna())


def attach(d: pd.DataFrame) -> pd.DataFrame:
    d = d.merge(load_oi(), on=["date", "ticker"], how="left", validate="one_to_one").dropna(subset=["oi_raw"])
    d["oi"] = d["oi_raw"] - d.groupby("date")["oi_raw"].transform("mean")
    return d.reset_index(drop=True)


def folds(d: pd.DataFrame, day0=()):
    days = np.sort(d["date"].unique())
    for yr in TEST_YEARS:
        cut = days[np.searchsorted(days, np.datetime64(f"{yr}-01-01")) - EMBARGO]
        yield d[(d["date"] < cut) & ~d["date"].isin(day0)], d[d["date"].dt.year == yr].copy()


def lgb(**kw):
    return LGBMRegressor(**(dict(n_estimators=300, learning_rate=0.03, num_leaves=31, min_child_samples=500, subsample=0.7,
                                 subsample_freq=1, colsample_bytree=0.7, random_state=0, verbose=-1) | kw))


def run_label() -> None:
    from .initiator import build
    o = attach(pd.read_parquet(CACHE / "initiator_scores.parquet"))
    o["L"] = o["s"] * o["oi"]
    g = o.assign(판정=verdict(o["AI"]), 일치=(o["L"] > 0) * 100).groupby("판정")
    show("1. 기존 AI 판정과 실제 체결 방향", g.agg(n=("L", "size"), 체결방향_일치율=("일치", "mean"), 평균L=("L", "mean")))
    # 당일 주가를 통제: 같은 날 z 순위에 회귀한 잔차끼리의 상관
    r = o.groupby("date")[["AI", "L", "z"]].rank(pct=True) - .5
    for c in ("AI", "L"):
        b = (r[c] * r["z"]).groupby(o["date"]).sum() / (r["z"] ** 2).groupby(o["date"]).sum()
        o[c + "_res"] = r[c] - o["date"].map(b) * r["z"]
    d = attach(build(pd.read_parquet(PANEL), load_raw()))
    d["L"] = d["s"] * d["oi"]
    out = []
    for tr, te in folds(d, set(pd.read_parquet(EVENTS)["day0"])):
        te["재학습 AI"] = lgb().fit(tr[FEATURES], tr["L"]).predict(te[FEATURES])
        mu, sd = tr[FEATURES].mean(), tr[FEATURES].std()
        A = lambda x: np.column_stack([np.ones(len(x)), ((x[FEATURES] - mu) / sd).clip(-3, 3)])
        te["선형"] = A(te) @ np.linalg.lstsq(A(tr), tr["L"], rcond=None)[0]
        out.append(te)
    t = pd.concat(out)
    t["개인 반대편"] = -t["retail_side"]
    rows = {"기존 AI (주가로 학습)": daily_ic(o, "AI", "L"), "기존 AI, 당일 주가 통제": daily_ic(o, "AI_res", "L_res"),
            "당일 주가 방향 z": daily_ic(o, "z", "L")}
    rows |= {c: daily_ic(t, c, "L") for c in ["재학습 AI", "선형", "개인 반대편", "inst_side"]}
    show("2. 체결 방향 L 과의 표본외 순위상관", pd.DataFrame(rows, index=["순위상관", "t"]).T)
    show("   연도별: 외국인 방향과 체결 방향의 일치율(%)", (d["L"] > 0).groupby(d.date.dt.year).mean().mul(100).to_frame("일치율"))


def run_future() -> None:
    p = attach(pd.read_parquet(PANEL))
    p["s"] = np.sign(p["T_raw"])
    p["L"] = p["s"] * p["oi"]
    big = p[(p["s"] != 0) & (p["T_raw"].abs() >= p.groupby("date")["T_raw"].transform(lambda x: x.abs().median()))].reset_index(drop=True)
    for y in ["y5_skip", "y1", "y5", "y20", "y60"]:
        k = big.dropna(subset=[y]).reset_index(drop=True)
        lag = max(10, 2 * int(y[1:].split("_")[0]))
        show(f"{'주 지표: ' if y == 'y5_skip' else '보조: '}L 분위별 외국인 방향 {y} (%)", by_q(k, "L", k["s"] * k[y], lag))
    k = big.dropna(subset=["y5_skip"])
    c = np.select([(k.s > 0) & (k.oi > 0), (k.s > 0), (k.oi <= 0)], ["순매수·매수체결 우위", "순매수·매도체결 우위", "순매도·매도체결 우위"], "순매도·매수체결 우위")
    rows = {}
    for y in ["y0", "y5_skip", "y20"]:
        m = k[y].groupby([k["date"], c]).mean().unstack().dropna()
        rows |= {(y, n): nw_t(m[n], 40 if y == "y20" else 10) for n in m}
    show("보조: 외국인 방향 × 체결 방향 (초과수익률 %)", pd.DataFrame(rows, index=["평균", "t"]).T)
    # 당일 주가를 '체결이 민 부분'과 '체결 없이 움직인 부분'으로 나눠 본다 (둘을 함께 넣은 회귀)
    a = p.assign(체결방향=p["oi"], 당일수익=p["y0"], 직전4일=p["ret_5d"] - p["ret_1d"], 외국인=p["T"], 기관=p["inst_flow"],
                 시총=p["log_mcap"], 변동성=p["vol20"])
    xs = ["체결방향", "당일수익", "외국인", "기관", "직전4일", "시총", "변동성"]
    for y in ["y1", "y5_skip", "y20"]:
        show(f"보조: {y} 횡단면 회귀, 전체 표본 (%, 1σ 당)", fmb(a, y, xs, 40 if y == "y20" else 10))


BASE = ["f1", "i1", "r1", "c1", "f5", "i5", "r5", "f20", "i20", "ret_1d", "ret_5d", "ret_20d",
        "log_mcap", "illiq", "vol20", "retail_absorb", "flow_streak", "vol_x"]
OI = ["oi", "oi5", "oi20", "oi_res"]


def ml_panel() -> pd.DataFrame:
    r = load_raw().sort_values(["ticker", "date"]).merge(load_oi(), on=["date", "ticker"], how="left")
    g = r.groupby("ticker")
    cap = g["mcap"].shift(1)
    for k, n in zip(["foreign", "inst", "retail", "corp"], "firc"):
        r[n + "1"] = r[k].fillna(0) / cap * 100
        for w in (5, 20):
            r[f"{n}{w}"] = r.groupby("ticker")[n + "1"].transform(lambda s: s.rolling(w).sum())
    for w in (5, 20):
        r[f"oi{w}"] = g["oi_raw"].transform(lambda s: s.rolling(w, min_periods=w // 2).mean())
    r["vol_x"] = np.log(r["value"].where(r["value"] > 0) / g["value"].transform(lambda s: s.shift(1).rolling(20).mean()))
    cols = [c for c in r if c[:-1] in "firc" and c[-1:].isdigit()] + ["f20", "i20", "oi5", "oi20", "vol_x"]
    d = attach(pd.read_parquet(PANEL).merge(r[["date", "ticker"] + list(dict.fromkeys(cols))], on=["date", "ticker"]))
    dm = lambda c: d[c] - d.groupby("date")[c].transform("mean")
    x = dm("ret_1d")
    b = (d["oi"] * x).groupby(d["date"]).sum() / (d["oi"] ** 2).groupby(d["date"]).sum()
    d["oi_res"] = x - d["date"].map(b) * d["oi"]  # 체결 방향으로 설명되지 않는 당일 수익률
    # 횡단면 예측이므로 입력도 일자별 순위로 바꾼다
    d[BASE + OI] = d.groupby("date")[BASE + OI].rank(pct=True)
    return d.dropna(subset=BASE + OI + ["y5_skip"]).reset_index(drop=True)


def run_ml() -> None:
    d = ml_panel()
    d["target"] = d.groupby("date")["y5_skip"].rank(pct=True) - .5
    out = []
    for tr, te in folds(d):
        for n, cols in {"체결방향 제외": BASE, "체결방향 포함": BASE + OI}.items():
            te[n] = np.mean([lgb(num_leaves=15, min_child_samples=2000, random_state=i, n_estimators=200)
                             .fit(tr[cols], tr["target"]).predict(te[cols]) for i in range(3)], axis=0)
        out.append(te)
    o = pd.concat(out, ignore_index=True)
    rows, ls = {}, {}
    for n in ["체결방향 제외", "체결방향 포함"]:
        q = o.groupby("date")[n].rank(pct=True)
        hi, lo = o[q > .9].groupby("date")["y5_skip"].mean(), o[q <= .1].groupby("date")["y5_skip"].mean()
        ls[n] = hi - lo
        top = (q > .9).groupby([o["ticker"]]).transform(lambda s: s & s.shift(5, fill_value=False))
        rows[n] = dict(zip(["IC", "t(IC)", "롱숏 %", "t(롱숏)"], (*daily_ic(o, n, "y5_skip"), *nw_t(ls[n])))) | {
            "롱(초과) %": hi.mean(), "숏(초과) %": lo.mean(), "5일 뒤 잔류율": top.sum() / (q > .9).sum()}
    rows["차이 (포함−제외)"] = dict(zip(["롱숏 %", "t(롱숏)"], nw_t(ls["체결방향 포함"] - ls["체결방향 제외"])))
    show(f"y5_skip 예측, 표본외 {len(o):,} 관측", pd.DataFrame(rows).T)
    z = pd.DataFrame(ls)
    show("연도별 롱숏 (%/5일)", z.groupby(z.index.year).mean())


if __name__ == "__main__":
    {"label": run_label, "future": run_future, "ml": run_ml}[sys.argv[1]]()
