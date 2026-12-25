"""정기변경 분석의 강건성. 주 분석 결과를 본 뒤에 추가한 탐색적 검증이다."""
import numpy as np
import pandas as pd

from .data_krx import CACHE
from .reconstitution import build, ev_t, show


def main() -> None:
    p, info = build()
    s = p.copy()
    num = ["ar", "inst", "foreign", "retail", "pf"]
    s[num] = s[num].mul(s["change"], axis=0)
    s = s.merge(info[["event", "ticker", "turn"]], on=["event", "ticker"])
    first = s[s.k == 0].copy()
    first["low"] = first["turn"] <= first.groupby("change")["turn"].transform("median")
    # 이벤트마다 구성이 달라 생기는 차이를 없애려고 이벤트×편입/편출 안에서도 나눈다
    first["low_in"] = first["turn"] <= first.groupby(["event", "change"])["turn"].transform("median")
    s = s.merge(first[["event", "ticker", "low", "low_in"]], on=["event", "ticker"])
    W = {"[-20,-1]": (-20, -1), "[-10,-1]": (-10, -1), "[-1]": (-1, -1), "[0]": (0, 0), "[1]": (1, 1),
         "[1,5]": (1, 5), "[1,20]": (1, 20), "[-20,20]": (-20, 20), "[-20,0]": (-20, 0)}

    def cars(d):
        return {n: d[d.k.between(a, b)].groupby(["event", "ticker"])["ar"].sum().reset_index() for n, (a, b) in W.items()}

    rows = {}
    for n, c in cars(s).items():
        m = c.groupby("event")["ar"].mean()
        loo = [(lambda z: z.mean() / (z.std() / np.sqrt(len(z))))(m.drop(e)) for e in m.index]
        lo, hi = c["ar"].quantile([.05, .95])
        rows[n] = dict(zip(["평균", "t", "이벤트"], ev_t(c["ar"], c["event"]))) | {
            "중앙값(종목)": c["ar"].median(), "절단 평균": ev_t(c["ar"].clip(lo, hi), c["event"])[0],
            "절단 t": ev_t(c["ar"].clip(lo, hi), c["event"])[1], "1개 제외 t 최소": min(loo), "최대": max(loo),
            "양(+) 이벤트": int((m > 0).sum())}
    show("구간별 누적 AR (편입+, 편출−)", pd.DataFrame(rows).T)

    rows = {}
    for key, lab in [("low", "표본 전체 중앙값"), ("low_in", "이벤트 내 중앙값")]:
        for n, c in cars(s).items():
            c = c.merge(first[["event", "ticker", key]], on=["event", "ticker"])
            d = c.pivot_table(index="event", columns=key, values="ar").dropna()
            z = d[True] - d[False]
            rows[f"{lab} {n}"] = {"저유동성": d[True].mean(), "고유동성": d[False].mean(), "차이": z.mean(),
                                  "t": z.mean() / (z.std() / np.sqrt(len(z))), "이벤트": len(z)}
    show("유동성별 누적 AR", pd.DataFrame(rows).T)

    r = np.random.default_rng(0)
    rows = {}
    for n, a, b in [("당일", 0, 0), ("[-20,0]", -20, 0)]:
        for f in ["inst", "pf"]:
            m = s[s.k.between(a, b)].groupby(["event", "ticker"])[["ar", f]].sum().groupby("event").mean().to_numpy()
            bs = m[r.integers(0, len(m), (5000, len(m)))].sum(axis=1)
            q = np.quantile(bs[:, 0] / bs[:, 1], [.025, .975])
            rows[f"{n}, {'기관' if f == 'inst' else '기관+외국인'}"] = {"AR": m[:, 0].mean(), "수급(%)": m[:, 1].mean(),
                "배수": m[:, 0].sum() / m[:, 1].sum(), "95% 하한": q[0], "95% 상한": q[1]}
    show("수급 1%당 가격효과", pd.DataFrame(rows).T)

    # 평상시의 '외국인 순매수 ↔ 당일 수익률' 관계가 정기변경 당일에도 성립하는가.
    # 큰 수급일수록 단위당 효과가 작으므로, 선형 예측 대신 같은 크기 구간의 평상시 종목·일 평균과 비교한다.
    panel = pd.read_parquet(CACHE / "panel.parquet", columns=["date", "ticker", "T_raw", "y0"])
    panel = panel[~panel["date"].isin(p["event"].unique())]
    edges = [-np.inf, -2, -1.5, -1, -.75, -.5, -.25, -.1, 0, .1, .25, .5, .75, 1, 1.5, 2, np.inf]
    normal = panel.groupby(pd.cut(panel["T_raw"] / 100, edges), observed=True)["y0"].agg(["mean", "size"])
    raw0 = p[p.k == 0].copy()
    raw0["bin"] = pd.cut(raw0["foreign"], edges)
    raw0["pred"] = raw0["bin"].map(normal["mean"]).astype(float) * raw0["change"]
    raw0["act"] = raw0["ar"] * raw0["change"]
    normal["정기변경 AR"], normal["정기변경 n"] = raw0.groupby("bin", observed=True)["ar"].mean(), raw0.groupby("bin", observed=True).size()
    show("외국인 순매수 크기(시총 %)별 당일 초과수익률: 평상시 vs 정기변경 당일", normal.rename(columns={"mean": "평상시", "size": "평상시 n"}))
    print(f"\n평상시 관계로 예측한 AR(부호 조정) {ev_t(raw0['pred'], raw0['event'])[0]:+.2f}%, "
          f"실제 {ev_t(raw0['act'], raw0['event'])[0]:+.2f}%, 차이 t={ev_t(raw0['act'] - raw0['pred'], raw0['event'])[1]:.1f}")


if __name__ == "__main__":
    main()
