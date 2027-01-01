"""KOSDAQ150 재현용 자료. 요청 하나마다 저장하므로 멈춰도 같은 명령으로 이어받는다.

    python -m research.flow_elasticity.kosdaq_data
순서: 구성종목(만기일·다음 거래일, 매년 1·7월 초) → 이벤트 당일 전 종목 수급 → 전 거래일 전 종목 시세 → 구성 기간의 종목별 수급
"""
from __future__ import annotations

import sys
import time

import pandas as pd

from .data_krx import CACHE
from .matched_data import INVESTORS, POST, PRE
from .reconstitution_data import expiry_days

OUT = CACHE / "kosdaq"
COLS = {"TDD_CLSPRC": "close", "FLUC_RT": "ret_pct", "MKTCAP": "mcap", "ACC_TRDVAL": "value"}


def num(c: pd.Series) -> pd.Series:
    return pd.to_numeric(c.astype(str).str.replace(",", ""), errors="coerce")


def cached(name: str, fn) -> pd.DataFrame:
    """KRX 가 간헐적으로 오류 페이지를 준다. 간격을 늘려 가며 재시도하고, 계속 실패하면 멈춘다."""
    path = OUT / f"{name}.parquet"
    if not path.exists():
        for wait in (3, 5, 10, 20, 40, 80, 160, None):
            try:
                x = fn()
                if x.empty:
                    raise ValueError("빈 응답")
                break
            except Exception as exc:
                if wait is None:
                    raise RuntimeError(f"{name}: {type(exc).__name__} {exc}") from exc
                time.sleep(wait)
        x.to_parquet(path)
        time.sleep(.4)
    return pd.read_parquet(path)


def calendar() -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.read_parquet(CACHE / "index.parquet")["date"]).astype("datetime64[ns]")


def members(d: pd.Timestamp) -> set[str]:
    from pykrx.website.krx.market.core import 지수구성종목

    x = cached(f"mem_{d:%Y%m%d}", lambda: 지수구성종목().fetch(d.strftime("%Y%m%d"), "203", "2")[["ISU_SRT_CD"]])
    if not 140 <= len(x) <= 160:
        raise RuntimeError(f"{d}: {len(x)}종목")
    return set(x["ISU_SRT_CD"])


def events():
    """matched_data.events_and_calendar 와 같은 형식."""
    cal = calendar()
    rows = []
    for d0, eff in expiry_days(cal):
        a, b = members(d0), members(eff)
        rows += [(d0, t, (t in b) - (t in a)) for t in sorted(a | b)]
    ev = pd.DataFrame(rows, columns=["day0", "ticker", "change"])
    ok = [d for d, g in ev.groupby("day0") if g["change"].any() and cal.get_loc(d) + 40 < len(cal)]
    return ev[ev["day0"].isin(ok)], cal, ok


def membership() -> pd.DataFrame:
    """KOSPI200 과 같은 방식: 매년 1·7월 첫 거래일의 명단을 다음 명단까지 쓴다."""
    cal = calendar()
    first = [cal[cal.searchsorted(d)] for d in pd.date_range(cal[0].replace(day=1), cal[-1], freq="6MS")]
    return pd.concat([pd.DataFrame({"asof": d, "ticker": sorted(members(d))}) for d in first], ignore_index=True)


def spans(mem: pd.DataFrame, end: pd.Timestamp) -> list[tuple[str, pd.Timestamp, pd.Timestamp]]:
    """종목별로 구성 기간을 덮는, 2년 이하의 조회 구간."""
    out = []
    snaps = sorted(mem["asof"].unique())
    nxt = dict(zip(snaps, [*snaps[1:], end + pd.Timedelta(days=1)]))
    for t, g in mem.groupby("ticker"):
        s = None
        for a in sorted(g["asof"]):
            if s is not None and a == e + pd.Timedelta(days=1) and (nxt[a] - s).days <= 730:
                e = nxt[a] - pd.Timedelta(days=1)
                continue
            if s is not None:
                out.append((t, s, e))
            s, e = a, nxt[a] - pd.Timedelta(days=1)
        out.append((t, s, e))
    return out


def prices(d: pd.Timestamp) -> pd.DataFrame:
    from pykrx.website.krx.market.core import 전종목시세

    def get():
        r = 전종목시세().fetch(d.strftime("%Y%m%d"), "KSQ")
        x = r[list(COLS)].rename(columns=COLS).apply(num)
        return x.assign(date=d, ticker=r["ISU_SRT_CD"], name=r["ISU_ABBRV"], isin=r["ISU_CD"])
    return cached(f"day_{d:%Y%m%d}", get)


def day_flow(d: pd.Timestamp) -> None:
    from pykrx.website.krx.market.core import 투자자별_순매수상위종목

    s, x = d.strftime("%Y%m%d"), {}
    for k, name in INVESTORS.items():
        r = cached(f"inv_{s}_{k}", lambda: 투자자별_순매수상위종목().fetch(s, s, "KSQ", k)[["ISU_SRT_CD", "NETBID_TRDVAL"]])
        x[name] = num(r.set_index("ISU_SRT_CD")["NETBID_TRDVAL"])
    x = pd.DataFrame(x).fillna(0)
    x["foreign"] = x.pop("f1") + x.pop("f2")
    x.rename_axis("ticker").reset_index().assign(win="day0").to_parquet(OUT / f"flow_{s}.parquet")


def ticker_flow(t: str, isin: str, a: pd.Timestamp, b: pd.Timestamp) -> pd.DataFrame:
    from pykrx.website.krx.market.core import 투자자별_거래실적_개별종목_일별추이_일반 as Flow

    def get():
        r = Flow().fetch(a.strftime("%Y%m%d"), b.strftime("%Y%m%d"), isin, 2, 3)  # 거래대금, 순매수
        x = pd.DataFrame({"date": pd.to_datetime(r["TRD_DD"], format="%Y/%m/%d"), "inst": num(r["TRDVAL1"]), "corp": num(r["TRDVAL2"]),
                          "retail": num(r["TRDVAL3"]), "foreign": num(r["TRDVAL4"])})
        return x.assign(ticker=t)
    return cached(f"tk_{t}_{a:%Y%m%d}", get)


def load_kosdaq() -> pd.DataFrame:
    """normal_days() 에 넣을 종목·일 자료."""
    cal, mem = calendar(), membership()
    keep = set(mem["ticker"])
    px = pd.concat([x[x["ticker"].isin(keep)] for x in (pd.read_parquet(p) for p in sorted(OUT.glob("day_*.parquet")))])
    fl = pd.concat([pd.read_parquet(p) for p in sorted(OUT.glob("tk_*.parquet"))]).drop_duplicates(["date", "ticker"])
    for x in (px, fl, mem):
        c = "asof" if "asof" in x else "date"
        x[c] = x[c].astype("datetime64[ns]")
    raw = px.merge(fl, on=["date", "ticker"], how="left", validate="one_to_one").sort_values("date")
    raw = pd.merge_asof(raw, pd.DataFrame({"asof": sorted(mem["asof"].unique())}), left_on="date", right_on="asof")
    raw = raw.merge(mem.assign(in_index=True), on=["asof", "ticker"], how="left")
    raw["in_index"] = raw["in_index"].eq(True)
    return raw.sort_values(["ticker", "date"]).reset_index(drop=True)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    ev, cal, days0 = events()
    print("이벤트별 변경:", {f"{d:%Y-%m}": int((g["change"] != 0).sum()) for d, g in ev.groupby("day0")}, flush=True)
    for d in days0:
        if not (OUT / f"flow_{d:%Y%m%d}.parquet").exists():
            day_flow(d)
    print("이벤트 당일 수급 완료", flush=True)
    isin = {}
    for i, d in enumerate(cal):
        isin.update(prices(d).set_index("ticker")["isin"])
        if i % 200 == 0:
            print(f"시세 {i}/{len(cal)}", flush=True)
    for d in days0:
        i = cal.get_loc(d)
        pd.concat([prices(x) for x in cal[i - PRE:i + POST + 1]], ignore_index=True).to_parquet(OUT / f"price_{d:%Y%m%d}.parquet")
    print("시세 완료", flush=True)
    sp = spans(membership(), cal[-1])
    for i, (t, a, b) in enumerate(sp):
        ticker_flow(t, isin[t], a, b)
        if i % 100 == 0:
            print(f"종목 수급 {i}/{len(sp)}", flush=True)
    print("전체 완료", flush=True)


if __name__ == "__main__":
    sys.exit(main())
