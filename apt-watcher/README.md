# 🏠 네이버 부동산 급매 감시기 (apt-watcher)

관심 아파트 단지·평형의 **매매 매물을 매시간 점검**해서, 같은 층 구간(저/중/고층) 기존 최저가보다 1,000만원 이상 싼 급매가 나오면 텔레그램/이메일로 알려줍니다.
매일 정해진 시각(기본 오전 9시)에는 **"급매 있음/없음" 요약**을 보냅니다.

기본 감시 대상: 송파레미니스1단지, 송파레미니스2단지, 감일파크센트레빌. 모두 **국민평수(전용 84㎡, 34평형)**.

> ⚠️ **반드시 개인 PC(한국 IP)에서 실행하세요.** 네이버 부동산은 해외·클라우드 IP를 차단할 수 있습니다.
> 네이버의 비공식 내부 API를 사용하므로, 사이트가 바뀌면 수정이 필요할 수 있습니다.

## 1. 설치

```bash
cd apt-watcher
python -m venv .venv
# Windows: .venv\Scripts\activate    /  Mac: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # Windows: copy .env.example .env
```

### 텔레그램 알림 설정 (권장, 5분)
1. 텔레그램에서 **@BotFather** → `/newbot` → 봇 토큰을 `.env`의 `TELEGRAM_BOT_TOKEN`에 입력
2. 만든 봇에게 아무 메시지나 보낸 뒤 **@userinfobot**에게서 내 ID를 받아 `TELEGRAM_CHAT_ID`에 입력
3. `python -m apt_watcher test-notify` → 휴대폰으로 메시지가 오면 성공

## 2. 사용법

```bash
python -m apt_watcher status          # 지금 바로 조회해서 현황 출력 (첫 실행 시 단지번호 자동 검색·저장)
python -m apt_watcher run             # 1회 점검: 새로 나온 급매만 알림
python -m apt_watcher run --summary   # 1회 점검 + 요약도 발송
python -m apt_watcher loop            # 매시 정각 자동 점검 (창을 켜두는 방식)
```

### 단지 추가 / 삭제 / 설정

```bash
python -m apt_watcher list
python -m apt_watcher search 헬리오시티                       # 단지번호 확인
python -m apt_watcher add 헬리오시티                          # 국민평수(84㎡) 기본, 단지번호 자동 검색
python -m apt_watcher add 위례자연앤래미안 --area-min 98 --area-max 102   # 다른 평형
python -m apt_watcher set 감일파크센트레빌 --target-price 14억5000    # 목표가 이하 무조건 알림
python -m apt_watcher set 감일파크센트레빌 --clear target_price
python -m apt_watcher remove 헬리오시티
```

`watchlist.yaml`을 직접 편집해도 됩니다. `loop` 실행 중에도 수정 사항이 다음 점검부터 반영됩니다.

## 3. 급매 판정 기준 (`watchlist.yaml` → `settings`)

**같은 층 구간 안에서 기존 최저가보다 1,000만원 이상 싸게 나온 매물 = 급매** (`low_gap_manwon`)

- 층 구간: 저층 / 중층 / 고층 (전체 층수를 3등분. 예: 25층 단지면 1~8층 저층, 9~16층 중층, 17~25층 고층).
  네이버에 '저/중/고'로만 표시된 매물은 그 표시를 따릅니다.
- 기존 최저가: **새로 나온 매물**은 이전 점검부터 있던 매물 중 최저가와 비교합니다.
  싼 매물 두 개가 동시에 나와도 둘 다 잡힙니다. 기존 매물이 호가를 내린 경우는 나머지 전체 매물 중 최저가와 비교합니다.
- 예) 고층 최저가가 16억인데 고층 매물이 15억 9,000 이하로 나오면 알림 → `[고층] 15억 9,000 … 고층 기존 최저가 16억보다 1,000만원 저렴`

보조 규칙 (선택):

| 설정 | 기본값 | 설명 |
|---|---|---|
| 단지별 `target_price` | 없음 | 목표가 이하이면 층 무관하게 알림 |
| `keywords` | 끔 | 예: `[급매, 급처]` — 설명에 포함되면 알림 (중개사 홍보 문구가 많아 기본은 끔) |
| `alert_price_drop` | false | true면 급매가 아니어도 호가 인하 시 알림 |

- 한 호수를 여러 중개사가 올린 경우 하나로 묶고, 같은 집끼리는 비교하지 않습니다.
- 같은 매물·같은 가격은 **한 번만** 알립니다. 가격이 다시 내려가면 또 알립니다.
- 일일 요약에는 단지별 **층 구간별 최저가와 매물 수**가 표시됩니다.

## 4. PC 켜두고 매시간 자동 실행

**방법 A — 가장 간단:** 터미널에서 `python -m apt_watcher loop` 실행 후 창을 켜둡니다.

**방법 B — Windows 작업 스케줄러 (창 없이):**
작업 스케줄러 → 기본 작업 만들기 → 트리거 "매일", 고급 설정에서 "반복 간격 1시간, 기간 무기한"
→ 동작 "프로그램 시작":
- 프로그램: `C:\...\apt-watcher\.venv\Scripts\python.exe`
- 인수: `-m apt_watcher run`
- 시작 위치: `C:\...\apt-watcher`

**방법 C — Mac/Linux cron:** `crontab -e`
```
1 * * * * cd /path/to/apt-watcher && .venv/bin/python -m apt_watcher run >> cron.log 2>&1
```

※ PC가 절전 모드면 실행되지 않습니다. 전원 옵션에서 절전을 끄세요.

## 5. 문제 해결

- **"인증 토큰을 얻지 못했습니다"** →
  `pip install playwright && playwright install chromium` 후 재실행하면 브라우저로 토큰을 자동으로 받습니다.
- **429 오류** → 요청이 많아 일시 차단된 상태입니다. 자동으로 대기 후 재시도합니다. `request_delay_sec`를 늘리세요.
- **단지 검색이 엉뚱한 단지로 됨** → `search` 명령으로 정확한 단지번호를 확인한 뒤 `watchlist.yaml`의 `complex_no`에 직접 넣으세요.
- 로그: `apt_watcher.log`, 매물 이력 DB: `data/apt_watcher.db`

## 테스트

```bash
pip install pytest && python -m pytest -q
```
