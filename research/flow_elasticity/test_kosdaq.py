import pandas as pd

from .kosdaq_data import spans


def test_spans_cover_membership_without_overlap():
    snaps = pd.date_range("2018-01-02", periods=8, freq="182D")
    mem = pd.DataFrame([(d, "A") for d in snaps] + [(snaps[0], "B"), (snaps[3], "B")], columns=["asof", "ticker"])
    out = spans(mem, snaps[-1] + pd.Timedelta(days=100))
    a = [(s, e) for t, s, e in out if t == "A"]
    assert a[0][0] == snaps[0] and a[-1][1] == snaps[-1] + pd.Timedelta(days=100)
    assert all((e - s).days <= 730 for s, e in a)
    assert all(nxt[0] - cur[1] == pd.Timedelta(days=1) for cur, nxt in zip(a, a[1:]))
    assert [s for t, s, _ in out if t == "B"] == [snaps[0], snaps[3]]
