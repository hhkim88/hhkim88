"""KOSDAQ150 재현: KOSPI200 에서 얻은 결과가 새 표본에서도 나오는가.

    python -m research.flow_elasticity.kosdaq

KOSDAQ 자료를 보기 전에 정한 설계. 짝맞춤 방법과 기준값은 matched.py / matched_checks.py 의 것을 바꾸지 않는다.
KOSPI200 에서는 아래 R2 가 결과를 본 뒤에 추가한 탐색적 분석이었다. 여기서는 사전에 정한 주 검정이다.

표본: 정기변경일의 KOSDAQ150 편입·편출 종목 중 |외국인 순매수| ≥ 시총 0.25%, 외국인과 기관의 방향이 반대.
      짝은 정기변경일 ±5일과 3·9월 만기일을 뺀 KOSDAQ150 구성종목의 종목·일 10개.
주 검정
  R1  외국인 수급의 부호·크기와 종목 특성만 맞추면, 외국인 방향의 당일 초과수익률이 짝보다 낮다 (실제 − 짝 < 0).
  R2  거래 상대방(기관·개인 수급)까지 맞추면 그 차이가 줄어든다 (R1 차이 − R2 차이 < 0, 이벤트별 짝지은 검정).
  판단: R1 과 R2 가 모두 양측 5% 에서 예상 부호면 '재현'. 하나만이면 '부분 재현'. 그 밖은 '재현 실패'.
  표본이 이벤트 8개 미만이거나 종목 30개 미만이면 '판단 불가' 로 보고한다.
평상시 검정 (이벤트가 아닌 날, 표본이 커서 검정력이 높다)
  R3  |외국인 순매수| ≥ 0.25% 인 종목·일을 외국인 반대편에 더 크게 선 쪽(기관/개인)으로 나누고, 같은 날의 차이
      (기관 반대편 − 개인 반대편) 를 월 단위로 평균한다. 예상: 음(-). KOSPI200 에서도 같은 계산을 해 나란히 보고한다.
      기관·개인 수급에는 당일 주가에 대한 반응이 섞여 있으므로 인과 검정이 아니다.
보조: 모든 편입·편출 종목의 B, 위약 C1·C2, 외국인 매수·매도별 결과, 이벤트 당일의 투자자별 수급.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .kosdaq_data import OUT, events, load_kosdaq
from .matched import M, event_cross_section, flow_match, normal_days, quarter_expiries, show, tt


def role_gap(pool: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    p = pool[pool["foreign"].abs() >= .25].copy()
    s = np.sign(p["foreign"])
    p["z"] = s * p["ar0"]
    inst, ret = -s * p["inst"], -s * p["retail"]  # 양수 = 외국인 반대편
    p["상대"] = np.where(np.maximum(inst, ret) <= 0, "없음", np.where(inst > ret, "기관", "개인"))
    p = p[p["상대"] != "없음"]
    d = p.pivot_table(index="date", columns="상대", values="z")
    gap = (d["기관"] - d["개인"]).dropna()
    desc = p.groupby("상대")["z"].agg(["mean", "size"]).T
    return desc, gap


def main() -> None:
    src = events()
    ev, cal, days0 = src
    x, n = event_cross_section(src, OUT), normal_days(load_kosdaq())
    tr = x[x["change"] != 0]
    print(f"이벤트 {tr.event.nunique()}, 편입 {(tr.change > 0).sum()}, 편출 {(tr.change < 0).sum()}, 평상시 종목·일 {len(n):,}")
    flows = ["r0", "inst", "foreign", "retail"]
    sg = tr[flows].mul(tr["change"], axis=0)
    show("이벤트 당일 (편입 +, 편출 −; r0 은 원수익률 %, 수급은 시총 %)", pd.DataFrame({c: tt(sg[c], tr["event"]) for c in flows}).T)

    near = np.unique(np.concatenate([cal[max(0, cal.get_loc(d) - 5):cal.get_loc(d) + 6] for d in ev["day0"].unique()]))
    q = quarter_expiries(cal)
    pool = n[~n["date"].isin(near) & ~n["date"].isin(q)]
    opp_pool = pool[pool["foreign"] * pool["inst"] < 0]
    big = tr[tr["foreign"].abs() >= .25]
    opp = big[big["foreign"] * big["inst"] < 0]

    a = flow_match(opp, pool, M)
    b = flow_match(opp, opp_pool, M + ["inst", "retail"], cal=.25)
    both = a["diff"].notna() & b["diff"].notna()
    a, b = a[both], b[both]
    print(f"\n주 검정 표본: 종목 {len(a)} (짝이 없어 제외 {(~both).sum()}), 이벤트 {a.event.nunique()}")
    main_ = {"R1 외국인 수급만 맞춤": tt(a["diff"], a["event"]), "거래 상대방까지 맞춤": tt(b["diff"], b["event"]),
             "R2 = R1 − 거래 상대방까지": tt(a["diff"] - b["diff"], a["event"])}
    show("주 검정 (외국인 방향 × 당일 초과수익률, 실제 − 짝, %p)", pd.DataFrame(main_).T)
    show("수준 (%)", pd.DataFrame({"실제": [a["act"].mean()], "짝: 외국인 수급만": [a["norm"].mean()], "짝: 거래 상대방까지": [b["norm"].mean()]}))
    show("짝 균형, 거래 상대방까지", b[["fgap", *M, "inst", "retail"]].mean().to_frame().T)
    r1, r2 = main_["R1 외국인 수급만 맞춤"], main_["R2 = R1 − 거래 상대방까지"]
    if len(a) < 30 or a["event"].nunique() < 8:
        v = "판단 불가"
    else:
        k = sum(r["평균"] < 0 and r["p"] < .05 for r in (r1, r2))
        v = ["재현 실패", "부분 재현", "재현"][k]
    print(f"\n**사전에 정한 판단: {v}**")

    from .matched_data import events_and_calendar
    kev, kcal, _ = events_and_calendar()
    knear = np.unique(np.concatenate([kcal[max(0, kcal.get_loc(d) - 5):kcal.get_loc(d) + 6] for d in kev["day0"].unique()]))
    kn = normal_days()
    kpool = kn[~kn["date"].isin(knear) & ~kn["date"].isin(q)]
    rows = {}
    for name, p in [("KOSDAQ150", pool), ("KOSPI200", kpool)]:
        desc, gap = role_gap(p)
        r = tt(gap, gap.index.to_period("M"))
        rows[name] = {"기관 반대편": desc.loc["mean", "기관"], "n": desc.loc["size", "기관"], "개인 반대편": desc.loc["mean", "개인"],
                      "n ": desc.loc["size", "개인"], "같은 날 차이": r["평균"], "t": r["t"], "95% 하한": r["95% 하한"], "95% 상한": r["95% 상한"], "월": r["이벤트"]}
    show("R3 평상시: 외국인 방향 × 당일 초과수익률 (%), 거래 상대방별", pd.DataFrame(rows).T)

    T = {"B 편입·편출 전체": big, "  외국인 매수": big[big["foreign"] > 0], "  외국인 매도": big[big["foreign"] < 0],
         "C1 3·9월 만기일": n[n["date"].isin(q) & (n["foreign"].abs() >= .25)].rename(columns={"date": "event"}),
         "C2 같은 날 유지 종목": x[(x["change"] == 0) & x["member"] & (x["foreign"].abs() >= .25)]}
    rows = {}
    for k, t in T.items():
        d = flow_match(t, pool, M).dropna()
        rows[k] = {"실제": d["act"].mean(), "짝": d["norm"].mean(), **tt(d["diff"], d["event"])}
    show("보조: 외국인 수급만 맞춤 (평균 = 실제 − 짝)", pd.DataFrame(rows).T)


if __name__ == "__main__":
    main()
