"""KOSPI200 정기변경: 정보와 거의 무관한 패시브 수급이 가격을 움직이는가.

결과를 보기 전에 정한 설계
  day 0  : 만기일(적용 직전 거래일). 패시브 자금은 이날 종가 부근에 교체한다.
  AR     : 수익률 − 기준군 평균. 기준군 = 같은 이벤트의 유지 종목 중 시총 하위 절반 (편입·편출 종목과 규모가 비슷).
  부호   : 편입 +1, 편출 −1 을 곱해 합친다. 수급 = 기관+외국인 순매수 / 전일 시총(%).
  구간   : 발표 전 [-40,-21], 발표~직전 [-20,-1], 당일 [0], 이후 [1,5] [1,20] [1,40]. 발표는 대략 -10~-20 거래일.
  가설   : H1 당일 수급>0  H2 당일 AR>0 (수급 효과)  H3 이후 CAR<0 (되돌림=일시적 압력)
           H4 유동성이 낮은 종목에서 당일 AR 이 더 크다
  추론   : 이벤트(날짜) 단위 평균의 t 검정과 이벤트 부트스트랩. 종목 단위 t 는 과대평가되므로 쓰지 않는다.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data_krx import CACHE, load_raw
from .reconstitution_data import EVENTS

PRE, POST = 40, 40
WINDOWS = {"[-40,-21]": (-40, -21), "[-20,-1]": (-20, -1), "[0]": (0, 0),
           "[1,5]": (1, 5), "[1,20]": (1, 20), "[1,40]": (1, 40)}


def build() -> tuple[pd.DataFrame, pd.DataFrame]:
    raw = load_raw()
    cal = pd.DatetimeIndex(np.sort(raw["date"].unique()))
    raw["pf"] = raw["inst"] + raw["foreign"]
    P = {c: raw.pivot(index="date", columns="ticker", values=c).reindex(cal)
         for c in ["ret_pct", "mcap", "value", "inst", "foreign", "retail", "pf"]}
    lag = P["mcap"].shift(1)
    ev = pd.read_parquet(EVENTS)
    paths, info, lost = [], [], []
    for d0, g in ev.groupby("day0"):
        i = cal.get_loc(d0)
        if not g["change"].any() or i + POST >= len(cal):
            continue
        days = cal[i - PRE:i + POST + 1]
        stay = [t for t in g.loc[g["change"] == 0, "ticker"] if t in lag]
        cap = lag.loc[days[0], stay].dropna()
        ctrl = cap[cap <= cap.median()].index
        bench = P["ret_pct"].loc[days, ctrl].mean(axis=1)
        for t, s in g.loc[g["change"] != 0, ["ticker", "change"]].itertuples(index=False):
            ok = t in lag and P["ret_pct"].loc[days, t].notna().all() and (P["value"].loc[days, t] > 0).all()
            if not ok:  # 신규상장·합병·거래정지로 전 구간이 없는 종목
                lost.append((d0, t, s))
                continue
            x = pd.DataFrame({"k": range(-PRE, POST + 1), "ar": (P["ret_pct"].loc[days, t] - bench).to_numpy()})
            for f in ["inst", "foreign", "retail", "pf"]:
                x[f] = (P[f].loc[days, t].fillna(0) / lag.loc[days, t] * 100).to_numpy()
            # 유동성: 발표 전 구간의 일평균 거래대금/시총
            turn = (P["value"].loc[days[:20], t] / lag.loc[days[:20], t]).mean() * 100
            paths.append(x.assign(event=d0, ticker=t, change=s))
            info.append((d0, t, s, turn, P["value"].loc[d0, t] / P["value"].loc[days[:20], t].mean()))
    print(f"제외 {len(lost)}건: 편입 {sum(s > 0 for *_, s in lost)}, 편출 {sum(s < 0 for *_, s in lost)}")
    return pd.concat(paths, ignore_index=True), pd.DataFrame(info, columns=["event", "ticker", "change", "turn", "vol_x"])


def ev_t(x: pd.Series, by: pd.Series) -> tuple[float, float, int]:
    m = x.groupby(by.to_numpy()).mean()
    return m.mean(), m.mean() / (m.std() / np.sqrt(len(m))), len(m)


def window_table(p: pd.DataFrame, cols=("ar", "pf", "inst", "foreign", "retail")) -> pd.DataFrame:
    out = {}
    for name, (a, b) in WINDOWS.items():
        w = p[p["k"].between(a, b)].groupby(["event", "ticker"])[list(cols)].sum().reset_index()
        out[name] = {k: v for c in cols for k, v in zip((c, f"t({c})"), ev_t(w[c], w["event"])[:2])}
    return pd.DataFrame(out).T


def boot_ratio(d: pd.DataFrame, n: int = 5000, seed: int = 0):
    """당일 AR 합 / 당일 수급 합 (이벤트 IV Wald 추정치)과 이벤트 부트스트랩 90% 구간."""
    s = d.groupby("event")[["ar", "pf"]].mean().to_numpy()
    r = np.random.default_rng(seed).integers(0, len(s), (n, len(s)))
    b = s[r].sum(axis=1)
    return s[:, 0].sum() / s[:, 1].sum(), *np.quantile(b[:, 0] / b[:, 1], [.05, .95])


def show(title, df):
    print(f"\n### {title}\n\n{df.round(3).to_markdown()}")


def main() -> None:
    p, info = build()
    print(f"분석 대상: {info.event.nunique()}개 이벤트, 편입 {(info.change > 0).sum()}, 편출 {(info.change < 0).sum()}; "
          f"당일 거래대금 배수 중앙값 {info.vol_x.median():.1f}배")
    signed = p.copy()
    num = ["ar", "inst", "foreign", "retail", "pf"]
    signed[num] = signed[num].mul(signed["change"], axis=0)
    show("편입−편출 합산 (부호 조정, AR %·수급 시총대비 %)", window_table(signed))
    show("편입만", window_table(p[p.change > 0]))
    show("편출만", window_table(p[p.change < 0]))
    k = signed.groupby(["event", "k"])[num].mean().groupby("k").mean()
    show("만기일 전후 일별 (합산)", k.loc[-5:5])
    # 위약검정: 이벤트와 무관한 날들의 |t| 분포 속에서 당일 t 의 위치
    ts = {j: ev_t(g["ar"], g["event"])[1] for j, g in signed.groupby("k")}
    pl = np.array([v for j, v in ts.items() if j < -20 or j > 5])
    print(f"\n위약 {len(pl)}일의 t: 표준편차 {pl.std():.2f}, |t|>|당일 t={ts[0]:.2f}| 비율 {(abs(pl) >= abs(ts[0])).mean():.2f}")
    d0 = signed[signed.k == 0].merge(info[["event", "ticker", "turn"]], on=["event", "ticker"])
    est = {"전체": d0, "편입": d0[d0.change > 0], "편출": d0[d0.change < 0]}
    d0["low_liq"] = d0["turn"] <= d0.groupby("change")["turn"].transform("median")
    est |= {"저유동성": d0[d0.low_liq], "고유동성": d0[~d0.low_liq]}
    show("당일 가격충격: 시총 1% 수급당 AR(%)", pd.DataFrame(
        {n: (len(g), *ev_t(g["ar"], g["event"])[:2], *ev_t(g["pf"], g["event"])[:2], *boot_ratio(g)) for n, g in est.items()},
        index=["종목수", "AR", "t(AR)", "수급", "t(수급)", "충격배수", "90% 하한", "90% 상한"]).T)
    c = d0.pivot_table(index="event", columns="low_liq", values="ar").dropna()
    df = c[True] - c[False]
    print(f"\nH4 저유동성−고유동성 당일 AR 차이: {df.mean():.2f}%p, t={df.mean() / (df.std() / np.sqrt(len(df))):.2f}, 이벤트 {len(df)}")
    signed.to_parquet(CACHE / "reconstitution_paths.parquet")


if __name__ == "__main__":
    main()
