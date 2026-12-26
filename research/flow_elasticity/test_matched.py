import numpy as np
import pandas as pd

from .matched import M, flow_match


def _pool(n, seed):
    r = np.random.default_rng(seed)
    d = pd.DataFrame(r.normal(size=(n, len(M))), columns=M)
    d["foreign"] = r.normal(size=n)
    # 수익률은 수급과 시총에 함께 의존한다. 짝을 맞추지 않으면 시총 효과가 섞인다
    d["ar0"] = 5 * d["foreign"] + 2 * d["lcap"] + r.normal(size=n)
    return d


def test_flow_match_recovers_known_gap():
    pool, t = _pool(40000, 0), _pool(600, 1)
    t["lcap"] += 1
    t = t[t["foreign"].abs().between(.25, 1.5)].assign(event=1)
    s = np.sign(t["foreign"])
    same = flow_match(t, pool, M)
    gap = flow_match(t.assign(ar0=t["ar0"] - 3 * s), pool, M)
    assert (gap["fgap"].abs() <= .15 * t["foreign"].abs() + 1e-9).all()
    assert abs(same["diff"].mean()) < .35
    assert abs(gap["diff"].mean() + 3) < .35


def test_flow_match_reports_missing():
    pool = _pool(2000, 0).query("foreign < 1")
    t = _pool(5, 1).assign(event=1, foreign=9.0)
    assert flow_match(t, pool, M)["diff"].isna().all()
