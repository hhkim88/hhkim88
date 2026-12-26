"""한국투자증권 API 로 종목별 일별 매수·매도 체결량을 받는다. 사용자 PC 에서 실행한다.

    pip install requests pandas pyarrow
    python kis_collect.py --test      # 삼성전자만 조회해 키와 제공 기간을 확인
    python kis_collect.py             # 전체 수집. 중단되면 다시 실행해 이어받는다

- 앱키·시크릿은 실행할 때 입력한다 (화면에 표시되지 않고 파일로 저장되지 않는다).
  환경변수 KIS_APP_KEY, KIS_APP_SECRET 이 있으면 그것을 쓴다.
- 시세 조회 API 하나만 호출한다. 주문·계좌 기능은 없다.
- 같은 폴더의 kis_tickers.txt 를 읽고, 결과를 kis_volume.parquet 로 저장한다.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
import time
from pathlib import Path

import pandas as pd
import requests

BASE = "https://openapi.koreainvestment.com:9443"
PATH = "/uapi/domestic-stock/v1/quotations/inquire-daily-trade-volume"
TR_ID = "FHKST03010800"
HERE = Path(__file__).parent
PARTS, OUT = HERE / "kis_parts", HERE / "kis_volume.parquet"
WINDOW = 130  # 달력일. 한 번에 최대 100거래일까지 받을 수 있다
PAUSE = 0.12  # 초당 약 8건 이하


class ApiError(RuntimeError):
    pass


class KIS:
    def __init__(self):
        self.key = os.environ.get("KIS_APP_KEY") or getpass.getpass("앱키: ").strip()
        self.secret = os.environ.get("KIS_APP_SECRET") or getpass.getpass("시크릿: ").strip()
        self.s = requests.Session()
        r = self.s.post(BASE + "/oauth2/tokenP", timeout=20, json={
            "grant_type": "client_credentials", "appkey": self.key, "appsecret": self.secret})
        j = r.json()
        if "access_token" not in j:
            raise ApiError(f"토큰 발급 실패: {j.get('error_code')} {j.get('error_description')} (1분 뒤 다시 시도)")
        self.token = j["access_token"]

    def volume(self, ticker: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
        params = {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": ticker, "FID_PERIOD_DIV_CODE": "D",
                  "FID_INPUT_DATE_1": f"{start:%Y%m%d}", "FID_INPUT_DATE_2": f"{end:%Y%m%d}"}
        head = {"authorization": f"Bearer {self.token}", "appkey": self.key, "appsecret": self.secret,
                "tr_id": TR_ID, "custtype": "P"}
        for wait in (1, 5, 30, None):
            time.sleep(PAUSE)
            try:
                j = self.s.get(BASE + PATH, params=params, headers=head, timeout=20).json()
            except (requests.RequestException, ValueError) as exc:
                msg = type(exc).__name__  # 예외 본문은 출력하지 않는다
            else:
                if j.get("rt_cd") == "0":
                    rows = [x for x in j.get("output2") or [] if x.get("stck_bsop_date")]
                    d = pd.DataFrame(rows, columns=["stck_bsop_date", "total_shnu_qty", "total_seln_qty"])
                    d.columns = ["date", "buy_qty", "sell_qty"]
                    # 상장 전·폐지 후 구간은 날짜가 "0" 인 행이 온다
                    d["date"] = pd.to_datetime(d["date"].astype(str), format="%Y%m%d", errors="coerce")
                    d = d.dropna(subset=["date"])
                    for c in ("buy_qty", "sell_qty"):
                        d[c] = pd.to_numeric(d[c], errors="coerce")
                    return d[d["date"].between(start, end)]
                msg = f"{j.get('msg_cd')} {j.get('msg1')}"
            if wait is None:
                raise ApiError(f"{ticker} {start:%Y-%m-%d}: {msg}")
            time.sleep(wait)


def windows(start: str, end: str):
    e, s0 = pd.Timestamp(end), pd.Timestamp(start)
    while e >= s0:
        s = max(s0, e - pd.Timedelta(days=WINDOW - 1))
        yield s, e
        e = s - pd.Timedelta(days=1)


def one(api: KIS, t: str, start: str, end: str) -> pd.DataFrame:
    d = pd.concat([api.volume(t, s, e) for s, e in windows(start, end)], ignore_index=True)
    return d.drop_duplicates("date").sort_values("date").assign(ticker=t).reset_index(drop=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="20180101")
    ap.add_argument("--end", default="20261130")
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()
    api = KIS()

    d = one(api, "005930", a.start, a.end)
    ok = d[(d["buy_qty"] > 0) & (d["sell_qty"] > 0)]
    if ok.empty:
        sys.exit("삼성전자 자료가 비어 있습니다. 이 메시지를 알려주세요.")
    print(f"삼성전자 {len(ok)}일, {ok['date'].min():%Y-%m-%d} ~ {ok['date'].max():%Y-%m-%d}")
    print(ok.tail(3).to_string(index=False))
    if a.test:
        return

    first = f"{ok['date'].min():%Y%m%d}"  # 제공되지 않는 과거는 조회하지 않는다
    PARTS.mkdir(exist_ok=True)
    tickers, bad = (HERE / "kis_tickers.txt").read_text().split(), 0
    for i, t in enumerate(tickers, 1):
        path = PARTS / f"{t}.parquet"
        if not path.exists():
            try:
                d = one(api, t, first, a.end)
                if d.empty:
                    print(f"자료 없음 {t}")
                d.to_parquet(path)
                bad = 0
            except ApiError as exc:
                print(f"건너뜀 {exc}")
                bad += 1
                if bad >= 5:
                    sys.exit("연속 5종목 실패로 멈춥니다. 잠시 뒤 다시 실행하면 이어받습니다.")
        if i % 10 == 0:
            print(f"{i}/{len(tickers)}", flush=True)
    done = [pd.read_parquet(p) for p in sorted(PARTS.glob("*.parquet"))]
    out = pd.concat([x for x in done if len(x)], ignore_index=True)
    out.to_parquet(OUT)
    print(f"완료: {OUT} ({out['ticker'].nunique()}종목, {len(out):,}행)")


if __name__ == "__main__":
    main()
