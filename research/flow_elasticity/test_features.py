"""build_panel 의 시점 정합성 검사: python -m pytest research/flow_elasticity/test_features.py"""
import numpy as np
import pandas as pd

from .features import X_COLS, W_COLS, build_panel


def fake_raw(n=30, days=160, seed=0):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2023-01-02", periods=days)
    mkt = pd.DataFrame({"date": dates, "mkt_close": 300 * np.exp(np.cumsum(rng.normal(0, .01, days)))})
    out = []
    for i in range(n):
        f, inst, corp = rng.normal(0, 1e9, (3, days))
        out.append(pd.DataFrame({
            "date": dates, "ticker": f"{i:06d}", "close": 1000.0, "ret_pct": rng.normal(0, 2, days),
            "mcap": 1e12 * (i + 1), "value": 1e10, "shares": 1e9, "foreign": f, "inst": inst,
            "corp": corp, "retail": -f - inst - corp, "in_index": True}))
    return pd.concat(out).merge(mkt, on="date").sort_values(["ticker", "date"]).reset_index(drop=True)


def test_y_alignment():
    raw = fake_raw()
    p = build_panel(raw).set_index(["date", "ticker"])
    r = raw.pivot(index="date", columns="ticker", values="ret_pct")
    d = p.index[1000][0]
    i = r.index.get_loc(d)
    for col, a, b in [("y0", 0, 1), ("y1", 1, 2), ("y5", 1, 6), ("y5_skip", 2, 7)]:
        want = r.iloc[i + a:i + b].sum()
        np.testing.assert_allclose(p.loc[d, col], (want - want.mean()).loc[p.loc[d].index], atol=1e-9)


def test_no_lookahead():
    """t 이후 데이터를 바꿔도 t 의 T, X, W 는 그대로여야 한다. t 당일 수급을 바꿔도 X 는 그대로여야 한다."""
    raw = fake_raw()
    base = build_panel(raw).set_index(["date", "ticker"])
    t = raw["date"].unique()[120]
    num = ["ret_pct", "mcap", "value", "foreign", "inst", "retail"]
    fut = raw.copy()
    fut[num] = fut[num].mask(fut["date"] > t, fut[num] * 3.7)
    pd.testing.assert_frame_equal(base.loc[t, ["T"] + X_COLS + W_COLS],
                                  build_panel(fut).set_index(["date", "ticker"]).loc[t, ["T"] + X_COLS + W_COLS])
    now = raw.copy()
    now.loc[now["date"] == t, ["foreign", "retail"]] *= -2.5
    pd.testing.assert_frame_equal(base.loc[t, X_COLS], build_panel(now).set_index(["date", "ticker"]).loc[t, X_COLS])


def test_halted_and_nonmember_rows_dropped():
    raw = fake_raw()
    t = raw["date"].unique()[120]
    m = (raw["date"] == t) & (raw["ticker"] == "000003")
    raw.loc[m, ["value"]] = 0
    raw.loc[m, ["foreign", "inst", "retail", "corp"]] = np.nan
    raw.loc[raw["ticker"] == "000004", "in_index"] = False
    p = build_panel(raw)
    assert not ((p["date"] == t) & (p["ticker"] == "000003")).any()
    assert "000004" not in set(p["ticker"])
    assert (p["ticker"] == "000003").sum() > 50


def test_initiator_features_ignore_same_day_return():
    """당일 수익률을 바꿔도 주도/수용 모델의 입력은 변하지 않아야 한다 (동어반복 방지)."""
    from .initiator import FEATURES, build
    raw = fake_raw()
    t = raw["date"].unique()[120]
    alt = raw.copy()
    alt.loc[alt["date"] == t, "ret_pct"] = alt.loc[alt["date"] == t, "ret_pct"] * -3 + 1
    a, b = (build(build_panel(x), x).set_index(["date", "ticker"]) for x in (raw, alt))
    pd.testing.assert_frame_equal(a.loc[t, FEATURES], b.loc[t, FEATURES])
    assert not np.allclose(a.loc[t, "z"], b.loc[t, "z"])
