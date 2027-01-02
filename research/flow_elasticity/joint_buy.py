"""외국인과 기관의 동반 매수가 이후 5일 수익률을 예측하는가.

    python -m research.flow_elasticity.joint_buy

결과를 보기 전에 정한 설계
  동반 매수: 외국인과 기관의 순매수(시총 대비)가 모두 그날 지수 구성종목의 상위 30%.
  결과: t+2 ~ t+6 누적 초과수익률 (구성종목 평균 대비, %). 수급은 장 마감 후 확정되므로 하루를 건너뛴다.
  추론: 일별 평균의 시계열, Newey-West 시차 10.
  주 검정  KOSPI200 에서 동반 매수 종목의 평균이 0 과 다른가 (양측 5%). KOSDAQ150 은 같은 기준의 재현.
          두 시장 모두 양(+)이고 유의하면 '예측력 있음', 하나면 '불확실', 없으면 '확인되지 않음'.
  보조    t+1~t+5, 부호만 쓴 동반 매수, 최근 5일 누적 수급, 외국인만/기관만, 동반 매도, 동반 매수의 추가 효과(상호작용),
          당일·직전 5일 수익률을 통제한 일별 횡단면 회귀, 전후반 기간.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm

from .data_krx import load_raw
from .kosdaq_data import load_kosdaq
from .matched import show


def nw(s: pd.Series, lag: int = 10) -> dict:
    s = s.dropna()
    m = sm.OLS(s.to_numpy(), np.ones(len(s))).fit(cov_type="HAC", cov_kwds={"maxlags": lag})
    lo, hi = m.conf_int()[0]
    return {"평균 %": m.params[0], "t": m.tvalues[0], "95% 하한": lo, "95% 상한": hi, "일수": len(s)}


def panel(raw: pd.DataFrame) -> pd.DataFrame:
    d = raw.sort_values(["ticker", "date"]).reset_index(drop=True)
    base = d[d["in_index"]].groupby("date")["ret_pct"].mean()
    d["ar"] = d["ret_pct"] - d["date"].map(base)
    g = d.groupby("ticker")
    d["fwd"] = sum(g["ar"].shift(-k) for k in range(2, 7))
    d["fwd1"] = sum(g["ar"].shift(-k) for k in range(1, 6))
    d["past5"] = sum(g["ar"].shift(k) for k in range(1, 6))
    cap1 = g["mcap"].shift(1)
    for c in ("foreign", "inst"):
        d[c[0]] = d[c] / cap1 * 100
        d[c[0] + "5"] = d.groupby("ticker")[c[0]].transform(lambda s: s.rolling(5).sum())
    d = d[d["in_index"] & d["value"].gt(0)].dropna(subset=["f", "i", "ar"]).copy()
    for c in ("f", "i", "f5", "i5"):
        d["q" + c] = d.groupby("date")[c].rank(pct=True)
    return d


def daily(d: pd.DataFrame, mask: pd.Series, y: str = "fwd") -> pd.Series:
    return d[mask].groupby("date")[y].mean()


def regress(d: pd.DataFrame, x: list[str]) -> pd.DataFrame:
    """일별 횡단면 회귀 계수의 평균 (Fama-MacBeth)."""
    z = d.dropna(subset=["fwd", *x])
    out = {t: np.linalg.lstsq(np.c_[np.ones(len(g)), g[x].to_numpy(float)], g["fwd"].to_numpy(), rcond=None)[0][1:]
           for t, g in z.groupby("date") if len(g) > 50}
    b = pd.DataFrame(out, index=x).T
    return pd.DataFrame({c: nw(b[c]) for c in x}).T


def analyse(name: str, raw: pd.DataFrame) -> dict:
    d = panel(raw)
    F, I, f, i = d["qf"] >= .7, d["qi"] >= .7, d["qf"] <= .3, d["qi"] <= .3
    masks = {"주 검정: 동반 매수 (각 상위 30%)": F & I, "외국인만 상위 30%": F & ~I, "기관만 상위 30%": I & ~F, "동반 매도 (각 하위 30%)": f & i,
             "부호만: 둘 다 순매수": (d["f"] > 0) & (d["i"] > 0), "각 상위 10%": (d["qf"] >= .9) & (d["qi"] >= .9),
             "최근 5일 누적, 각 상위 30%": (d["qf5"] >= .7) & (d["qi5"] >= .7)}
    rows = {k: {**nw(daily(d, m)), "종목/일": m.sum() / d["date"].nunique()} for k, m in masks.items()}
    both = F & I
    rows["동반 매수, t+1~t+5"] = nw(daily(d, both, "fwd1"))
    rows["동반 매수, 당일"] = nw(daily(d, both, "ar"))
    mid = d["date"].median()
    rows["동반 매수, 전반"] = nw(daily(d, both & (d["date"] <= mid)))
    rows["동반 매수, 후반"] = nw(daily(d, both & (d["date"] > mid)))
    rows["동반 매수 − 동반 매도"] = nw(daily(d, both) - daily(d, f & i))
    show(f"{name}: t+2~t+6 초과수익률 (별도 표시 제외)", pd.DataFrame(rows).T)
    win = (d.loc[both, "fwd"].dropna() > 0).mean()
    print(f"\n동반 매수 이후 초과수익률이 양(+)인 비율 {win:.1%}, 전체 종목 {(d['fwd'].dropna() > 0).mean():.1%}, 표본 {both.sum():,}")
    d["외국인"], d["기관"], d["동반"] = F.astype(int), I.astype(int), both.astype(int)
    d["당일"], d["직전5일"] = (d[c].clip(*d[c].quantile([.01, .99])) for c in ("ar", "past5"))
    show(f"{name}: 횡단면 회귀 (동반 = 외국인·기관 각각의 효과를 넘는 추가 효과)", regress(d, ["외국인", "기관", "동반", "당일", "직전5일"]))
    return rows["주 검정: 동반 매수 (각 상위 30%)"]


def main() -> None:
    r = [analyse("KOSPI200", load_raw()), analyse("KOSDAQ150", load_kosdaq())]
    k = sum(x["t"] > 1.96 for x in r)
    print(f"\n**사전에 정한 판단: {['확인되지 않음', '불확실', '예측력 있음'][k]}**")


if __name__ == "__main__":
    main()
