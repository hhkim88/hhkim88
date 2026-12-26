"""matched.py 의 결과를 본 뒤에 추가한 탐색적 검증.

    python -m research.flow_elasticity.matched_checks
"""
import numpy as np
import pandas as pd

from .matched import M, event_cross_section, events_and_calendar, flow_match, normal_days, quarter_expiries, show, tt


def main() -> None:
    x, n = event_cross_section(), normal_days()
    ev, cal, _ = events_and_calendar()
    near = np.unique(np.concatenate([cal[max(0, cal.get_loc(d) - 5):cal.get_loc(d) + 6] for d in ev["day0"].unique()]))
    q = quarter_expiries(cal)
    pool = n[~n["date"].isin(near) & ~n["date"].isin(q)]
    big = x[x["foreign"].abs() >= .25]
    T = {"변경 종목": big[big["change"] != 0], "같은 날 유지 종목": big[(big["change"] == 0) & big["member"]],
         "3·9월 만기일": n[n["date"].isin(q) & (n["foreign"].abs() >= .25)].rename(columns={"date": "event"})}

    # 1. 외국인 매수·매도별. 변경 종목과 유지 종목의 매수 비중이 다르면 B−C2 가 왜곡된다
    rows, by = {}, {}
    for k, t in T.items():
        for lab, g in [("매수", t[t["foreign"] > 0]), ("매도", t[t["foreign"] < 0])]:
            d = flow_match(g, pool, M).dropna()
            by[k, lab] = d.groupby("event")["diff"].mean()
            rows[f"{k}, 외국인 {lab}"] = {"실제": d["act"].mean(), "짝": d["norm"].mean(), **tt(d["diff"], d["event"])}
    show("1. 외국인 방향별 차이 (평균 = 실제 − 짝, %)", pd.DataFrame(rows).T)
    for lab in ["매수", "매도"]:
        z = (by["변경 종목", lab] - by["같은 날 유지 종목", lab]).dropna()
        show(f"1. 변경 − 유지, 외국인 {lab}", pd.DataFrame({"차이": tt(z, z.index)}).T)

    # 2. 거래 상대방까지 맞춘다. 평상시에도 기관 물량을 받아준 날이면 수익률이 같은가
    rows, bal = {}, {}
    for k, t in T.items():
        t = t[t["foreign"] * t["inst"] < 0]
        for lab, use in [("외국인 크기만", M), ("+기관·개인 수급", M + ["inst", "retail"])]:
            p = pool if use is M else pool[pool["foreign"] * pool["inst"] < 0]
            d = flow_match(t, p, use, cal=.15 if use is M else .25).dropna()
            rows[f"{k}, {lab}"] = {"실제": d["act"].mean(), "짝": d["norm"].mean(), **tt(d["diff"], d["event"])}
            if use is not M:
                bal[k] = d[["fgap", *use]].mean()
    show("2. 기관 반대편에 선 외국인: 짝 기준에 거래 상대방을 추가 (%)", pd.DataFrame(rows).T)
    show("2. 짝 균형 (표준화 차이)", pd.DataFrame(bal).T)

    # 3. 이벤트 하나씩 빼기
    d = flow_match(T["변경 종목"], pool, M).dropna().groupby("event")["diff"].mean()
    c = flow_match(T["같은 날 유지 종목"], pool, M).dropna().groupby("event")["diff"].mean()
    for lab, z in [("B", d), ("B − C2", (d - c).dropna())]:
        loo = [z.drop(e).mean() for e in z.index]
        print(f"\n{lab}: 이벤트 하나씩 뺀 평균 {min(loo):.2f} ~ {max(loo):.2f}, 음(-)인 이벤트 {int((z < 0).sum())}/{len(z)}")


if __name__ == "__main__":
    main()
