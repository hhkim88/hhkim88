"""정기변경 결과의 짝맞춤 비교. 5.2절의 '같은 크기의 외국인 수급, 다른 수익률' 이 다른 이유로 생겼는지 확인한다.

    python -m research.flow_elasticity.matched

이 자료의 결과를 보기 전에 정한 설계 (단, 평상시와의 단순 비교 결과 +6.7% 대 −0.7% 는 이미 알고 있다)

A. 같은 날의 비슷한 종목: 편입·편출 종목마다 같은 이벤트의 변경되지 않은 KOSPI 보통주 5개를 고른다.
   짝 기준은 모두 day 0 이전 값: 로그 시총(-21), [-20,-1] 누적수익률, [-40,-21] 변동성, [-40,-21] 회전율. 표준화 거리, 복원추출.
   결과: 종목 수익률 − 짝 평균 (편입 +, 편출 −). 구간 [0], [1], [1,5]. 가설: [0] 은 0 과 구별되지 않고 [1], [1,5] 는 음(-).
B. (주 검정) 다른 날의 같은 크기 외국인 수급: |외국인 순매수| ≥ 시총 0.25% 인 편입·편출 종목마다, 정기변경과 무관한 종목·일 중
   외국인 순매수의 부호가 같고 크기가 ±15% 이내인 것에서 로그 시총, 직전 20일 수익률, 변동성, 회전율이 가까운 10개를 고른다.
   결과: 외국인 방향 × 당일 초과수익률의 차이 (정기변경 − 짝). 가설: 음(-).
   보조: 짝 기준에 당일 거래대금 배수를 추가. 정기변경일은 거래가 평소의 4.8배라서다.
C. 위약검정: B 를 (1) 정기변경이 없는 3·9월 만기일의 KOSPI200 종목 (2) 정기변경 당일의 변경되지 않은 종목에 적용한다.
   여기서도 같은 크기의 차이가 나오면 '받아주는 역할' 이 아니라 '만기일' 의 특성이다.
D. 같은 날의 기울기: day 0 의 KOSPI 전 종목에서 수익률 = 외국인 수급 + 외국인 수급×변경 + 짝 변수 + 이벤트 고정효과.
   변경 종목의 기울기 차이가 음(-)인가. |수급| ≥ 0.1% 인 종목만. 표준오차는 이벤트 군집.
추론: 이벤트(날짜) 단위 평균의 t 검정(자유도 = 이벤트 수 − 1). 판단: B 가 5% 에서 음(-)이고, 같은 날짜에서 뺀 B−C(2) 도 음(-)이면 지지.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats

from .data_krx import CACHE, load_raw
from .matched_data import OUT, PRE, events_and_calendar

M = ["lcap", "car20", "vol", "turn"]


def tt(x: pd.Series, by) -> dict:
    m = x.groupby(np.asarray(by)).mean().dropna()
    se = m.std() / np.sqrt(len(m))
    q = stats.t.ppf(.975, len(m) - 1)
    return {"평균": m.mean(), "t": m.mean() / se, "p": 2 * stats.t.sf(abs(m.mean() / se), len(m) - 1),
            "95% 하한": m.mean() - q * se, "95% 상한": m.mean() + q * se, "이벤트": len(m), "종목": int(x.notna().sum())}


def nearest(x: np.ndarray, pool: np.ndarray, sd: np.ndarray, k: int) -> np.ndarray:
    return np.argsort((((pool - x) / sd) ** 2).sum(axis=1), kind="stable")[:k]


def event_cross_section(src=None, folder=OUT) -> pd.DataFrame:
    """이벤트마다 시장 보통주 전체의 짝 변수, 구간 수익률, 당일 수급. src = (이벤트, 달력, 분석일)."""
    ev, cal, days0 = src or events_and_calendar()
    out = []
    for d0 in days0:
        p = pd.read_parquet(folder / f"price_{d0:%Y%m%d}.parquet")
        p = p[p["ticker"].str.endswith("0") & ~p["name"].str.contains("스팩|리츠")]
        i = cal.get_loc(d0)
        P = {c: p.pivot(index="date", columns="ticker", values=c).reindex(cal[i - PRE:i + 6]) for c in ["ret_pct", "mcap", "value"]}
        r, cap, val = P["ret_pct"], P["mcap"], P["value"]
        good = r.notna().all() & (val > 0).all()  # 거래정지·신규상장 제외
        z = PRE  # day 0 의 행 번호
        x = pd.DataFrame({"lcap": np.log(cap.iloc[z - 21]), "car20": r.iloc[z - 20:z].sum(), "vol": r.iloc[:z - 20].std(),
                          "turn": np.log((val.iloc[:z - 20] / cap.iloc[:z - 20]).mean()),
                          "r0": r.iloc[z], "r1": r.iloc[z + 1], "r1_5": r.iloc[z + 1:z + 6].sum(),
                          "volx": np.log(val.iloc[z] / val.iloc[:z - 20].mean()), "cap1": cap.iloc[z - 1]})[good]
        f = pd.read_parquet(folder / f"flow_{d0:%Y%m%d}.parquet").query("win == 'day0'").set_index("ticker")
        for c in ["inst", "foreign", "retail"]:
            x[c] = f[c].reindex(x.index).fillna(0) / x["cap1"] * 100
        g = ev[ev["day0"] == d0].set_index("ticker")["change"]
        x["change"], x["member"] = g.reindex(x.index).fillna(0).astype(int), x.index.isin(g.index[g <= 0])
        # B 와 같은 정의의 초과수익률: 그날 KOSPI200 유지 종목 평균 대비
        x["ar0"] = x["r0"] - x.loc[x["member"], "r0"].mean()
        out.append(x.rename_axis("ticker").reset_index().assign(event=d0))
    return pd.concat(out, ignore_index=True)


def normal_days(raw: pd.DataFrame | None = None) -> pd.DataFrame:
    """시점별 지수 구성종목의 종목·일 (기본 KOSPI200). 짝 변수는 event_cross_section 과 같은 시차로 만든다."""
    raw = load_raw() if raw is None else raw
    g = raw.groupby("ticker")
    w = lambda s, fn: s.groupby(raw["ticker"]).transform(fn)
    cap1 = g["mcap"].shift(1)
    raw["lcap"] = np.log(g["mcap"].shift(21))
    raw["car20"] = w(raw["ret_pct"], lambda s: s.shift(1).rolling(20).sum())
    raw["vol"] = w(raw["ret_pct"], lambda s: s.shift(21).rolling(20).std())
    raw["turn"] = np.log(w(raw["value"] / raw["mcap"], lambda s: s.shift(21).rolling(20).mean()))
    raw["volx"] = np.log(raw["value"] / w(raw["value"], lambda s: s.shift(21).rolling(20).mean()))
    for c in ["inst", "foreign", "retail"]:
        raw[c] = raw[c] / cap1 * 100
    live = w(raw["value"].gt(0).astype(float), lambda s: s.rolling(41).min()).eq(1)
    x = raw[raw["in_index"] & live].copy()
    x["ar0"] = x["ret_pct"] - x.groupby("date")["ret_pct"].transform("mean")
    cols = ["date", "ticker", "ar0", "foreign", "inst", "retail", "volx", *M]
    return x[cols].replace([np.inf, -np.inf], np.nan).dropna().reset_index(drop=True)


def flow_match(T: pd.DataFrame, pool: pd.DataFrame, use: list[str], k: int = 10, cal: float = .15) -> pd.DataFrame:
    """T(열: event, foreign, ar0, 짝 변수)마다 외국인 수급의 부호와 크기가 같은 평상시 종목·일 k 개."""
    pool = pool.sort_values("foreign").reset_index(drop=True)
    f, X, ar = pool["foreign"].to_numpy(), pool[use].to_numpy(), pool["ar0"].to_numpy()
    big = pool.loc[pool["foreign"].abs() >= .25, use]
    sd, rows = big.std().to_numpy(), []
    for r, x in zip(T.itertuples(), T[use].to_numpy()):
        a, b = sorted((r.foreign * (1 - cal), r.foreign * (1 + cal)))
        i, j = np.searchsorted(f, [a, b])
        s = np.sign(r.foreign)
        if j - i < k:
            rows.append((r.event, s * r.ar0, np.nan, np.nan, *[np.nan] * len(use)))
            continue
        m = i + nearest(x, X[i:j], sd, k)
        rows.append((r.event, s * r.ar0, s * ar[m].mean(), f[m].mean() - r.foreign, *(x - X[m].mean(axis=0)) / sd))
    d = pd.DataFrame(rows, columns=["event", "act", "norm", "fgap", *use], index=T.index)
    return d.assign(diff=d["act"] - d["norm"])


def quarter_expiries(cal: pd.DatetimeIndex) -> list[pd.Timestamp]:
    """정기변경이 없는 3·9월 만기일. 목요일이 휴장이면 직전 거래일."""
    q = []
    for y in range(cal[0].year, cal[-1].year + 1):
        for m in (3, 9):
            d = pd.date_range(f"{y}-{m:02d}-01", periods=14)
            q.append(cal[cal.searchsorted(d[d.weekday == 3][1], side="right") - 1])
    return q


def show(title, df):
    print(f"\n### {title}\n\n{pd.DataFrame(df).round(3).to_markdown()}", flush=True)


def main() -> None:
    x = event_cross_section()
    n = normal_days()
    tr = x[x["change"] != 0].copy()
    ev, cal, days0 = events_and_calendar()
    print(f"이벤트 {tr.event.nunique()}, 편입 {(tr.change > 0).sum()}, 편출 {(tr.change < 0).sum()}, "
          f"이벤트당 대조 후보 중앙값 {x[x.change == 0].groupby('event').size().median():.0f}, 평상시 종목·일 {len(n):,}")

    # A
    outs = ["r0", "r1", "r1_5", "inst", "foreign"]
    rec, bal = [], []
    for e, g in x.groupby("event"):
        c = g[g["change"] == 0]
        sd = c[M].std().to_numpy()
        for t in g[g["change"] != 0].itertuples():
            v = np.array([getattr(t, m) for m in M])
            m = c.iloc[nearest(v, c[M].to_numpy(), sd, 5)]
            rec.append({"event": e, "change": t.change, **{o: t.change * (getattr(t, o) - m[o].mean()) for o in outs}})
            bal.append({**dict(zip(M, (v - m[M].mean().to_numpy()) / sd)), "change": t.change})
    A = pd.DataFrame(rec)
    show("A. 같은 날의 비슷한 종목 대비 (편입 +, 편출 −, %)", pd.DataFrame({o: tt(A[o], A["event"]) for o in outs}).T)
    show("A. 편입만", pd.DataFrame({o: tt(A.loc[A.change > 0, o], A.loc[A.change > 0, "event"]) for o in outs}).T)
    show("A. 편출만 (부호 조정)", pd.DataFrame({o: tt(A.loc[A.change < 0, o], A.loc[A.change < 0, "event"]) for o in outs}).T)
    show("A. 짝 균형 (표준화 차이)", pd.DataFrame(bal).groupby("change").mean())

    # B, C
    near = pd.DatetimeIndex(np.unique(np.concatenate([cal[max(0, cal.get_loc(d) - 5):cal.get_loc(d) + 6] for d in ev["day0"].unique()])))
    q = quarter_expiries(cal)
    pool = n[~n["date"].isin(near) & ~n["date"].isin(q)]
    T = {"B. 편입·편출 종목": tr[tr["foreign"].abs() >= .25],
         "C1. 3·9월 만기일": n[n["date"].isin(q) & (n["foreign"].abs() >= .25)].rename(columns={"date": "event"}),
         "C2. 같은 날 변경되지 않은 KOSPI200": x[(x["change"] == 0) & x["member"] & (x["foreign"].abs() >= .25)]}
    res = {}
    for lab, use in [("기본", M), ("+거래대금 배수", M + ["volx"])]:
        rows, balance = {}, {}
        for name, t in T.items():
            d = res[lab, name] = flow_match(t, pool, use)
            k = d.dropna()
            rows[name] = {"실제": tt(k["act"], k["event"])["평균"], "평상시 짝": tt(k["norm"], k["event"])["평균"],
                          **{("차이" if a == "평균" else a): b for a, b in tt(k["diff"], k["event"]).items()}, "짝 없음": len(d) - len(k)}
            balance[name] = k[["fgap", *use]].mean()
        show(f"B·C. 외국인 방향 × 당일 초과수익률 (%), {lab}", pd.DataFrame(rows).T)
        show(f"짝 균형, {lab}", pd.DataFrame(balance).T)
        b, c = (res[lab, k].dropna().groupby("event")["diff"].mean() for k in ["B. 편입·편출 종목", "C2. 같은 날 변경되지 않은 KOSPI200"])
        z = (b - c).dropna()
        show(f"B − C2 (같은 날짜), {lab}", pd.DataFrame({"차이": tt(z, z.index)}).T)
    b = res["기본", "B. 편입·편출 종목"].join(tr[["change", "foreign", "inst"]])
    b["역할"] = np.where(b["foreign"] * b["inst"] < 0, "기관 반대편", "기관과 같은 편")
    show("B. 세부", pd.DataFrame({k: tt(g["diff"], g["event"]) for k, g in
         [*b.dropna().groupby("역할"), ("편입", b[b.change > 0].dropna()), ("편출", b[b.change < 0].dropna())]}).T)

    # D
    d = x[x["foreign"].abs() >= .1].copy()
    d["ch"], d["fc"] = (d["change"] != 0).astype(int), d["foreign"].clip(-1.5, 1.5)
    rows = {}
    for lab, s in [("KOSPI 전체", d), ("KOSPI200 유지 + 변경", d[d["member"] | (d["change"] != 0)])]:
        s = s.assign(eid=s["event"].astype("int64").astype("category").cat.codes)
        m = smf.ols("ar0 ~ fc + fc:ch + ch + lcap + car20 + vol + turn + C(eid)", s).fit(cov_type="cluster", cov_kwds={"groups": s["eid"]}, use_t=True)
        for v in ["fc", "fc:ch"]:
            rows[f"{lab}: {v}"] = {"계수": m.params[v], "t": m.tvalues[v], "p": m.pvalues[v], "n": int(m.nobs), "변경 종목": int(s["ch"].sum())}
    show("D. 같은 날 기울기 (외국인 수급 시총 1%당 %)", pd.DataFrame(rows).T)


if __name__ == "__main__":
    main()
