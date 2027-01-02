# 수급의 조건부 가격효과 τ(X) 연구 파이프라인

질문: **외국인 순매수가 주가를 움직이는 국면은 언제인가?**
가설: 공매도 금지, 저유동성, 개인 흡수력 약화 구간에서 τ가 커진다 (빈틈 G1·G2·G3).

| 파일 | 역할 |
|---|---|
| `data_krx.py` | pykrx 로 KOSPI200(연도별 구성종목 합집합) 투자자별 순매수·시총·가격 수집, 공매도 금지기간 플래그 |
| `features.py` | 원시 패널 → y(t+1~t+h, 하루 건너뛴 t+2~t+6), T(외국인 순매수/시총, 횡단면 z), X(상태), W(교란 통제) |
| `simulate.py` | 정답 τ(X)를 아는 합성 패널 (수익률 추종·단기반전·뉴스·관측불가 정보 포함) |
| `models.py` | 교호작용 OLS, CausalForestDML, 이벤트 IV(2SLS), τ̂ 분위별 롱숏 검증 |
| `run_real.py` | 실데이터 분석: 기간별 평균효과, 상태 교호작용, walk-forward τ̂ 검증 |
| `ban_check.py` | 공매도 금지·재개 전후 비교 |
| `test_features.py` | 결과변수 정렬과 look-ahead 검사 |
| `run_simulation.py` | 방법론 검증 실험 → `results_simulation.md` |

```bash
pip install pykrx econml lightgbm statsmodels tabulate
python -m research.flow_elasticity.run_simulation          # 합성데이터 (~1분)
python -m research.flow_elasticity.data_krx                 # data.krx.co.kr 접속 필요, 약 1시간, 이어받기 가능
python -m research.flow_elasticity.run_real panel           # 이후 ols / cf <연도> / eval
```

## 시뮬레이션에서 확인한 것
수치는 `results_simulation.md`. 시드 1개의 결과이며, 효과 구조를 우리가 정한 가상 데이터이므로 **실제 시장에 대한 증거가 아니다.**

1. **단순 회귀는 편향된다**: 수익률 추종과 단기반전이 겹쳐 평균 τ 를 0.138 로 추정한다 (정답 0.246).
2. **교란이 모두 관측되면 CausalForestDML 이 이질성을 복원한다**: corr(τ̂, τ)=0.88. 수급 롱숏 수익률은 Q1 −0.06%, Q5 0.86% 이고 차이의 t=5.6. 중간 분위(Q2~Q4)는 구분되지 않는다.
3. **관측불가 정보매매가 있으면 순위는 맞지만 수준이 과대추정된다** (0.40 vs 0.246). 이벤트 IV 는 0.245 (se 0.037) 로, 비교 대상인 전체기간 정답 0.209 와 1 표준오차 이내다.

학습 기간에는 공매도 금지 첫 8개월(2023-11~2024-06)이 포함돼 있다. 처음 보는 레짐으로의 일반화를 시험한 것이 아니다.

## 실데이터 결과
`results_real.md` 참조. 당일 동행은 강하고 AI 가 그 강도를 구분하지만, 이후 수익률 예측력은 어떤 국면에서도 확인되지 않았다.

정기변경 분석은 `results_reconstitution.md`: 같은 크기의 외국인 순매수라도 평상시와 패시브 교체일의 당일 수익률이 전혀 다르다.

특정일 판정: `python -m research.flow_elasticity.initiator_score 2026-11-30`

## 다음 단계
- [x] KRX 수집, 패널 점검, walk-forward 검증, 공매도 전환점 비교
- [x] KOSPI200 정기변경 이벤트 분석 (`reconstitution*.py`, `results_reconstitution.md`)
- [x] 비슷한 종목·같은 크기 수급과의 짝맞춤 비교 (`matched*.py`, `results_matched.md`)
- [x] KOSDAQ150 재현 (`kosdaq*.py`, `results_kosdaq.md`). 사전 판단 '재현'. 단, 거래 상대방만으로는 차이가 설명되지 않는다
- [x] 외국인·기관 동반 매수의 5일 예측력 (`joint_buy.py`, `results_joint_buy.md`). 확인되지 않음
- [ ] 발표일 자료를 모아 발표 효과와 실행 효과를 분리
- [x] 주도/받아준 수급 구분 모델 (`initiator*.py`, `results_initiator.md`). 당일 사후 진단용이며 예측력은 없다
- [x] `kis_collect.py` 로 일별 매수·매도 체결량 수집 (사용자 PC), `trade_direction*.py` 분석, `results_trade_direction.md`
- [ ] 체결 방향의 약한 예측력을 2026-12 이후 새 자료로 재검증
