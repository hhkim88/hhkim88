"""정기변경 전후의 KOSPI 전 종목 시세와 투자자별 순매수 (대조군용).

    python -m research.flow_elasticity.matched_data flow   (또는 price)
"""
from __future__ import annotations

import sys

import pandas as pd

from .data_krx import CACHE, _polite
from .reconstitution_data import EVENTS

OUT = CACHE / "matched"
PRE, POST = 40, 5
# KRX 의 '외국인합계' = 외국인 + 기타외국인
INVESTORS = {"7050": "inst", "8000": "retail", "9000": "f1", "9001": "f2"}


def events_and_calendar():
    cal = pd.DatetimeIndex(pd.read_parquet(CACHE / "index.parquet")["date"]).astype("datetime64[ns]")
    ev = pd.read_parquet(EVENTS)
    ev["day0"] = ev["day0"].astype("datetime64[ns]")
    ok = [d for d, g in ev.groupby("day0") if g["change"].any() and cal.get_loc(d) + 40 < len(cal)]
    return ev[ev["day0"].isin(ok)], cal, ok


def main(what: str) -> None:
    from pykrx.website.krx.market.core import 전종목시세, 투자자별_순매수상위종목

    OUT.mkdir(exist_ok=True)
    _, cal, days0 = events_and_calendar()
    cols = {"TDD_CLSPRC": "close", "FLUC_RT": "ret_pct", "MKTCAP": "mcap", "ACC_TRDVAL": "value"}
    for d0 in days0:
        i = cal.get_loc(d0)
        path = OUT / f"flow_{d0:%Y%m%d}.parquet"
        if what == "flow" and not path.exists():
            parts = []
            for win, a, b in [("day0", 0, 0)]:
                s, e = cal[i + a].strftime("%Y%m%d"), cal[i + b].strftime("%Y%m%d")
                x = {}
                for k, name in INVESTORS.items():
                    # 상위 함수는 오류를 빈 표로 바꾸므로 하위 함수를 직접 불러 재시도되게 한다
                    r = _polite(f"flow {win} {k}", lambda: 투자자별_순매수상위종목().fetch(s, e, "STK", k))
                    if r.empty and name != "f2":
                        raise RuntimeError(f"{d0} {win} {k}: 빈 응답")
                    x[name] = (pd.to_numeric(r.set_index("ISU_SRT_CD")["NETBID_TRDVAL"].str.replace(",", ""))
                               if len(r) else pd.Series(dtype=float))
                x = pd.DataFrame(x).fillna(0)
                x["foreign"] = x.pop("f1") + x.pop("f2")
                parts.append(x.rename_axis("ticker").reset_index().assign(win=win))
            pd.concat(parts).to_parquet(path)
        path = OUT / f"price_{d0:%Y%m%d}.parquet"
        if what == "price" and not path.exists():
            fr = []
            for d in cal[i - PRE:i + POST + 1]:
                day = OUT / f"day_{d:%Y%m%d}.parquet"  # 중간에 멈춰도 이어받도록 하루씩 저장
                if not day.exists():
                    r = _polite(f"price {d:%Y%m%d}", lambda: 전종목시세().fetch(d.strftime("%Y%m%d"), "STK"))
                    x = r[list(cols)].rename(columns=cols).apply(lambda c: pd.to_numeric(c.str.replace(",", ""), errors="coerce"))
                    x.assign(date=d, ticker=r["ISU_SRT_CD"], name=r["ISU_ABBRV"]).to_parquet(day)
                fr.append(pd.read_parquet(day))
            pd.concat(fr, ignore_index=True).to_parquet(path)
        print(f"{what} {d0:%Y-%m-%d} done", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
