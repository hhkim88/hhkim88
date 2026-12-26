"""주도/수용 모델의 약점 점검. 주 결과를 본 뒤에 추가한 탐색적 검증이다."""
import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor

from .data_krx import CACHE, load_raw
from .initiator import FEATURES, FLOWS, build, by_q
from .models import nw_t
from .reconstitution_data import EVENTS
from .run_real import EMBARGO, PANEL, TEST_YEARS, show


def fmb(d: pd.DataFrame, y: str, xs: list[str], lags: int = 10) -> pd.DataFrame:
    """일별 횡단면 회귀 계수의 평균 (Fama-MacBeth). x 는 일자별 표준화."""
    k = d.dropna(subset=[y] + xs)
    z = k.groupby("date")[xs].transform(lambda s: (s - s.mean()) / s.std()).clip(-4, 4)
    co = {t: np.linalg.lstsq(np.column_stack([np.ones(len(i)), z.loc[i]]), k.loc[i, y], rcond=None)[0][1:]
          for t, i in k.groupby("date").groups.items() if len(i) > 40}
    c = pd.DataFrame(co, index=xs).T
    return pd.DataFrame({x: nw_t(c[x], lags) for x in xs}, index=["계수", "t"]).T


def main() -> None:
    o = pd.read_parquet(CACHE / "initiator_scores.parquet")
    ev = pd.read_parquet(EVENTS)
    raw = load_raw()

    # 1) 개인은 당일 주가에 역행하는가 → 수급 구성이 당일 주가의 대리변수인가
    p = pd.read_parquet(PANEL, columns=["date", "ticker", "y0"]).merge(raw[["date", "ticker", "mcap"] + FLOWS], on=["date", "ticker"])
    c = p.assign(**{f: p[f] / p["mcap"] for f in FLOWS}).groupby("date")[["y0"] + FLOWS].apply(
        lambda g: g.corr(method="spearman")["y0"].drop("y0"))
    show("1. 당일 수익률과 투자자별 순매수의 일별 순위상관 평균", c.mean().to_frame("상관"))

    # 2) 전일까지의 정보만으로 '내일의 외국인 수급이 주도할지' 알 수 있는가
    d = build(pd.read_parquet(PANEL), raw)
    days = np.sort(d["date"].unique())
    ex = ["log_mcap", "illiq", "vol20", "retail_absorb"]
    s_all = o[["date", "ticker", "AI", "z"]].sort_values(["ticker", "date"])
    res = []
    for yr in TEST_YEARS:
        cut = days[np.searchsorted(days, np.datetime64(f"{yr}-01-01")) - EMBARGO]
        tr, te = d[(d.date < cut) & ~d.date.isin(ev.day0)], d[d.date.dt.year == yr].copy()
        m = LGBMRegressor(n_estimators=200, learning_rate=.03, num_leaves=15, min_child_samples=1000, random_state=0, verbose=-1)
        te["ex"] = m.fit(tr[ex], tr["z"].clip(-4, 4)).predict(te[ex])
        res.append(te[["date", "ticker", "ex", "z"]])
    r = pd.concat(res)
    ic = lambda x, a: nw_t(x.groupby("date")[[a, "z"]].apply(lambda g: g[a].corr(g["z"], method="spearman")).dropna())
    s_all["lag"] = s_all.groupby("ticker")["AI"].shift(1)
    show("2. 사전 정보만 쓴 구분력 (당일 z 와의 순위상관)", pd.DataFrame(
        {"종목 상태만 (전일까지)": ic(r, "ex"), "같은 종목의 직전 AI 점수": ic(s_all.dropna(), "lag"), "참고: 당일 구성 포함 AI": ic(o, "AI")},
        index=["순위상관", "t"]).T)

    # 3) 정기변경 당일: 처음 보는 상황에서 점수의 '수준'도 맞는가
    x = o.merge(ev[ev.change != 0].rename(columns={"day0": "date"}), on=["date", "ticker"])
    x = x[x["s"] * x["change"] == -1]
    print(f"\n3. 정기변경 받아준 수급 {len(x)}건: AI 예측 z {x['AI'].mean():+.2f}, 선형 {x['선형'].mean():+.2f}, 실제 z {x['z'].mean():+.2f} "
          f"(이벤트 단위 se {x.groupby('date')['z'].mean().std() / np.sqrt(x['date'].nunique()):.2f}); 실제 z<=0 비율 {(x['z'] <= 0).mean():.0%}")
    same = o[(o["inst_side"] < -.9) & ~o["date"].isin(ev.day0)]
    show("   기관이 거의 전량 반대편(inst_side<-0.9)인 평상시 수급 안에서도 AI 가 z 를 구분하는가",
         pd.DataFrame({f"Q{q}": {"AI": g["AI"].mean(), "z": g["z"].mean(), "n": len(g)}
                       for q, g in same.groupby(pd.qcut(same["AI"], 5, labels=range(1, 6)), observed=True)}).T)

    # 4) 장 마감 후 아는 것을 모두 통제하면 점수에 이후 수익률 정보가 남는가
    k = o.assign(방향=o["s"], 방향x점수=o["s"] * (o["AI"] - o.groupby("date")["AI"].transform("mean")),
                 당일수익=o["y0"], 직전4일=o["ret_5d"] - o["ret_1d"], 시총=o["log_mcap"], 변동성=o["vol20"])
    for y in ["y5_skip", "y20"]:
        show(f"4. {y} 회귀 (%, 1σ 당)", fmb(k, y, ["방향", "방향x점수", "당일수익", "직전4일", "시총", "변동성"], 10 if y == "y5_skip" else 40))
    yrs = o.dropna(subset=["y5_skip"]).reset_index(drop=True)
    show("   y5_skip Q5−Q1 연도별", pd.DataFrame(
        {yr: by_q(g, "AI", g["s"] * g["y5_skip"]).loc["Q5-Q1"] for yr, g in yrs.groupby(yrs.date.dt.year)}).T)


if __name__ == "__main__":
    main()
