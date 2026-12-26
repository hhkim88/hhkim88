"""trade_direction 의 주 결과(t=2.7)를 본 뒤에 추가한 탐색적 분해·강건성 검증."""
import numpy as np
import pandas as pd

from .models import nw_t
from .run_real import PANEL, show
from .trade_direction import attach


def spread(d: pd.DataFrame, sig: str, y: str, n: int = 5, cap: bool = False) -> pd.Series:
    d = d.dropna(subset=[y])
    q = np.ceil(d.groupby("date")[sig].rank(method="first", pct=True) * n)
    m = d[y].groupby([d["date"], q]).mean().unstack()
    return (m[n] - m[1]).dropna()


def main() -> None:
    p = attach(pd.read_parquet(PANEL))
    p["s"] = np.sign(p["T_raw"])
    p["L"], p["sy"] = p["s"] * p["oi"], p["s"] * p["y5_skip"]
    big = p[(p.s != 0) & (p["T_raw"].abs() >= p.groupby("date")["T_raw"].transform(lambda x: x.abs().median()))].copy()
    R = np.random.default_rng(0)
    big["rs"] = R.choice([-1, 1], len(big))
    big["Lr"], big["ry"] = big["rs"] * big["oi"], big["rs"] * big["y5_skip"]
    rows = {"주 지표: 외국인 방향 × OI": nw_t(spread(big, "L", "sy")),
            "가짜 방향(무작위) × OI": nw_t(spread(big, "Lr", "ry")),
            "OI 만으로 정렬 (같은 표본)": nw_t(spread(big, "oi", "y5_skip")),
            "OI 만, 외국인 순매수 종목": nw_t(spread(big[big.s > 0], "oi", "y5_skip")),
            "OI 만, 외국인 순매도 종목": nw_t(spread(big[big.s < 0], "oi", "y5_skip"))}
    show("1. 외국인 때문인가, 체결 방향 자체인가 (Q5−Q1 y5_skip %)", pd.DataFrame(rows, index=["평균", "t"]).T)

    k = p.dropna(subset=["y5_skip"]).copy()
    # 당일 수익률 분위 안에서 OI 로 정렬: 가격이 같은데 체결 방향이 다른 종목 비교
    k["rq"] = np.ceil(k.groupby("date")["y0"].rank(method="first", pct=True) * 5)
    k["oq"] = np.ceil(k.groupby(["date", "rq"])["oi"].rank(method="first", pct=True) * 5)
    m = k["y5_skip"].groupby([k["date"], k["rq"], k["oq"]]).mean().unstack()
    e = (m[5] - m[1]).unstack()
    rows = {f"당일수익 {int(c)}분위": nw_t(e[c].dropna()) for c in e} | {"평균": nw_t(e.mean(axis=1).dropna())}
    show("2. 당일 수익률이 비슷한 종목끼리 OI Q5−Q1 (전체 표본)", pd.DataFrame(rows, index=["평균", "t"]).T)
    ds = e.mean(axis=1).dropna()
    main_ = spread(big, "L", "sy")
    yr = lambda x: pd.DataFrame({y: nw_t(g) for y, g in x.groupby(x.index.year)}, index=["평균", "t"]).T
    show("3. 연도별 (왼쪽: 주 지표, 오른쪽: 당일수익 통제 OI)", pd.concat([yr(main_), yr(ds)], axis=1))
    k["big_cap"] = k["log_mcap"] >= k.groupby("date")["log_mcap"].transform("median")
    rows = {}
    for n, g in {"대형 절반": k[k.big_cap], "소형 절반": k[~k.big_cap]}.items():
        rows[n] = nw_t(spread(g, "oi", "y5_skip"))
    rows["전체, y5_skip ±20% 절단"] = nw_t(spread(k.assign(y5_skip=k["y5_skip"].clip(-20, 20)), "oi", "y5_skip"))
    show("4. OI 단독 정렬의 강건성", pd.DataFrame(rows, index=["평균", "t"]).T)


if __name__ == "__main__":
    main()
