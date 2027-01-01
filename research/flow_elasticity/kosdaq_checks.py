"""KOSDAQ150 재현 결과를 본 뒤에 추가한 탐색적 점검. 사전에 정한 판단은 바꾸지 않는다.

    python -m research.flow_elasticity.kosdaq_checks
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .kosdaq_data import OUT, events, load_kosdaq
from .matched import M, event_cross_section, flow_match, normal_days, quarter_expiries, show, tt


def pair(t: pd.DataFrame, pool: pd.DataFrame, opp_pool: pd.DataFrame) -> pd.DataFrame:
    """같은 종목에 두 가지 짝을 붙인다: a = 외국인 수급만, b = 거래 상대방까지."""
    a, b = flow_match(t, pool, M), flow_match(t, opp_pool, M + ["inst", "retail"], cal=.25)
    d = a[["event", "act"]].assign(a=a["diff"], b=b["diff"], size_gap=b["lcap"], foreign=t["foreign"])
    return d.dropna()


def row(d: pd.DataFrame) -> dict:
    r1, b, r2 = tt(d["a"], d["event"]), tt(d["b"], d["event"]), tt(d["a"] - d["b"], d["event"])
    return {"실제": d["act"].mean(), "R1 차이": r1["평균"], "t": r1["t"], "상대방까지": b["평균"], "t ": b["t"],
            "R2": r2["평균"], "t  ": r2["t"], "시총 불균형": d["size_gap"].mean(), "이벤트": r1["이벤트"], "종목": len(d)}


def table(src, folder, raw=None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """한 시장의 점검 표. 돌려주는 값: 표, 주 표본의 짝, 이벤트 단면, 평상시 종목·일."""
    ev, cal, _ = src
    x, n = event_cross_section(src, folder), normal_days(raw)
    near = np.unique(np.concatenate([cal[max(0, cal.get_loc(d) - 5):cal.get_loc(d) + 6] for d in ev["day0"].unique()]))
    q = quarter_expiries(cal)
    pool = n[~n["date"].isin(near) & ~n["date"].isin(q)]
    opool = pool[pool["foreign"] * pool["inst"] < 0]
    T = {"편입·편출": opp(x[x["change"] != 0]), "위약: 같은 날 유지 종목": opp(x[(x["change"] == 0) & x["member"]]),
         "위약: 3·9월 만기일": opp(n[n["date"].isin(q)]).rename(columns={"date": "event"})}
    rows, main_ = {}, None
    for k, t in T.items():
        d = pair(t, pool, opool)
        main_ = d if main_ is None else main_
        rows |= {k: row(d), f"{k}, 외국인 매수": row(d[d["foreign"] > 0]), f"{k}, 외국인 매도": row(d[d["foreign"] < 0])}
    s = main_[main_["size_gap"].abs() <= .5]
    rows |= {"편입·편출, 시총 차이 0.5 표준편차 이내": row(s), "  그중 외국인 매수": row(s[s["foreign"] > 0]), "  그중 외국인 매도": row(s[s["foreign"] < 0])}
    return pd.DataFrame(rows).T, main_, x, pool


def opp(t: pd.DataFrame) -> pd.DataFrame:
    return t[(t["foreign"].abs() >= .25) & (t["foreign"] * t["inst"] < 0)]


def main() -> None:
    from .matched_data import OUT as KOSPI, events_and_calendar

    show("KOSPI200 탐색적 점검 (%p, t 는 이벤트 단위)", table(events_and_calendar(), KOSPI)[0])
    res, d, x, pool = table(events(), OUT, load_kosdaq())
    show("KOSDAQ150 탐색적 점검 (%p, t 는 이벤트 단위)", res)
    e = d.groupby("event")[["a", "b"]].mean()
    print(f"\nR1 이 음(-)인 이벤트 {(e.a < 0).sum()}/{len(e)}, R2 가 음(-)인 이벤트 {(e.a < e.b).sum()}/{len(e)}")
    lo = [tt(d.loc[d.event != v, "a"], d.loc[d.event != v, "event"])["평균"] for v in e.index]
    print(f"이벤트 하나씩 제외한 R1 차이: {min(lo):.2f} ~ {max(lo):.2f}")
    pp = opp(pool)
    for name, s in (("매수", pp[pp["foreign"] > 0]), ("매도", pp[pp["foreign"] < 0])):
        print(f"평상시 외국인 {name}, 기관 반대편: 외국인 방향 수익률 평균 {(np.sign(s['foreign']) * s['ar0']).mean():.2f}, n {len(s):,}")
    sg = x[x["change"] != 0]
    u = x[(x["change"] == 0) & x["member"]].groupby("event")[["r1", "r1_5"]].mean()
    for k in ("r1", "r1_5"):
        v = sg["change"] * (sg[k] - sg["event"].map(u[k]))
        show(f"이후 수익률 {k} (유지 종목 대비, 편입 +, 편출 −, %)", pd.DataFrame({k: tt(v, sg["event"])}).T)


if __name__ == "__main__":
    main()
