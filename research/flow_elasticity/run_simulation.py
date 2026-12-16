"""시뮬레이션 실험: 방법론이 정답 τ(X)를 복원하는지, 언제 실패하는지 검증.

    cd <repo> && python -m research.flow_elasticity.run_simulation
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm

from .features import W_COLS, X_COLS
from .models import baseline_ols, event_iv, fit_causal_forest, quintile_table
from .simulate import simulate

OUT = Path(__file__).parent / "results_simulation.md"
SPLIT = "2024-07-01"  # 학습: 공매도 금지 이전+초기 / 검증: 금지 후반 + 재개 이후


def run(kappa: float, lines: list[str]) -> None:
    t0 = time.time()
    df = simulate(n_stocks=150, n_days=900, kappa=kappa, seed=1)
    w_obs = W_COLS + ["news"]
    tr, te = df[df["date"] < SPLIT], df[df["date"] >= SPLIT]
    true_ate = te["tau"].mean()

    naive = sm.OLS(te["y"], sm.add_constant(te["T"])).fit().params["T"]
    ols = baseline_ols(tr, X_COLS, w_obs)
    cf = fit_causal_forest(tr, X_COLS, w_obs)
    tau_hat = cf.effect(te[X_COLS].to_numpy())
    _, iv = event_iv(df, w_obs)

    lines += [
        f"\n## 시나리오 κ = {kappa}  ({'관측불가 정보매매 있음' if kappa else '교란이 모두 관측됨'})\n",
        "| 추정치 | 평균 τ | 정답 평균 τ | 비고 |",
        "|---|---|---|---|",
        f"| 단순 회귀 y~T (검증기간) | {naive:.3f} | {true_ate:.3f} | 수익률 추종·뉴스 교란 미통제 |",
        f"| CausalForestDML (검증기간) | {tau_hat.mean():.3f} | {true_ate:.3f} | corr(τ̂, τ) = {np.corrcoef(tau_hat, te['tau'])[0, 1]:.3f}, "
        f"RMSE = {np.sqrt(np.mean((tau_hat - te['tau']) ** 2)):.3f} |",
        f"| 이벤트 IV 2SLS (전체) | {iv.params['T_hat']:.3f} (se {iv.bse['T_hat']:.3f}) | {df['tau'].mean():.3f} | 외생 수급만 사용 |",
        "",
        "**베이스라인 OLS 교호작용 계수 (학습기간)** — 정답: illiq⁺ 0.12(선형근사), short_ban 0.10, retail_absorb −0.08",
        "",
        "| 항 | 계수 | t |",
        "|---|---|---|",
    ]
    for c in ["T"] + [f"T:{x}" for x in X_COLS]:
        lines.append(f"| {c} | {ols.params[c]:.3f} | {ols.tvalues[c]:.1f} |")

    lines += ["", "**τ̂ 분위별 수급 롱숏(상위30%−하위30%) 5일 초과수익률(%, 검증기간)**", "",
              quintile_table(te, tau_hat).round(3).to_markdown(), ""]
    print(f"kappa={kappa} done in {time.time() - t0:.0f}s")


def main() -> None:
    lines = ["# 시뮬레이션 결과: 조건부 수급 효과 τ(X) 복원 실험",
             f"\n150종목 × 900영업일(2022-01 ~ 2025-06), 학습 < {SPLIT} ≤ 검증. 데이터 생성 과정은 `simulate.py` 참조."]
    for kappa in [0.0, 0.5]:
        run(kappa, lines)
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(OUT.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
