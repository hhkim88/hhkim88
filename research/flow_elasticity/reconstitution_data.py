"""KOSPI200 정기변경 이벤트 목록. 만기일(두 번째 목요일)과 다음 거래일의 구성종목을 비교한다.

    python -m research.flow_elasticity.reconstitution_data
"""
from __future__ import annotations

import pandas as pd

from .data_krx import CACHE, _polite

EVENTS = CACHE / "reconstitution.parquet"


def expiry_days(cal: pd.DatetimeIndex) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """(만기일, 적용일). 목요일이 휴장이면 직전 거래일."""
    out = []
    for y in range(cal[0].year, cal[-1].year + 1):
        for m in (6, 12):
            thu = pd.date_range(f"{y}-{m:02d}-01", periods=14, freq="D")
            thu = thu[thu.weekday == 3][1]
            if thu >= cal[-1]:
                continue
            i = cal.searchsorted(thu, side="right") - 1
            out.append((cal[i], cal[i + 1]))
    return out


def main() -> None:
    from pykrx import stock

    cal = pd.DatetimeIndex(pd.read_parquet(CACHE / "index.parquet")["date"])

    def members(d):
        r = _polite(f"members {d:%Y%m%d}", lambda: stock.get_index_portfolio_deposit_file("1028", d.strftime("%Y%m%d")))
        if len(r) < 190:
            raise RuntimeError(f"{d}: {len(r)}종목")
        return set(r)

    rows = []
    for day0, eff in expiry_days(cal):
        a, b = members(day0), members(eff)
        print(f"{day0:%Y-%m-%d}: 편입 {len(b - a)} 편출 {len(a - b)}", flush=True)
        rows += [(day0, t, 1) for t in sorted(b - a)] + [(day0, t, -1) for t in sorted(a - b)]
        rows += [(day0, t, 0) for t in sorted(a & b)]
    pd.DataFrame(rows, columns=["day0", "ticker", "change"]).to_parquet(EVENTS)


if __name__ == "__main__":
    main()
