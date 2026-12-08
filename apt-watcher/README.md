# 🏠 네이버 부동산 급매 감시기 (apt-watcher)

관심 아파트 단지·평형의 매매 매물을 **하루 1번(기본 오전 9시) 점검**합니다. 같은 층 구간(저/중/고층)에서 기존 최저가보다 1,000만원 이상 싼 급매가 있는지 확인해 **"급매 있음/없음" 메시지**를 텔레그램/이메일로 보냅니다.

기본 감시 대상: 송파레미니스1단지, 송파레미니스2단지, 감일파크센트레빌. 모두 **국민평수(전용 84㎡, 34평형)**.

> ⚠️ **반드시 개인 PC(한국 IP)에서 실행하세요.** 네이버 부동산은 해외·클라우드 IP를 차단할 수 있습니다.
> 네이버의 비공식 내부 API를 사용하므로, 사이트가 바뀌면 수정이 필요할 수 있습니다.

## 1. 설치 (Windows, 3단계)

1. **Python 설치**: https://www.python.org/downloads/ → 설치 첫 화면에서 **"Add python.exe to PATH" 체크**
2. **`setup.bat` 더블클릭**: 패키지 설치 → 텔레그램 연결 → 자가 진단까지 자동으로 진행됩니다.
   - 텔레그램 연결 중 안내에 따라 @BotFather에서 봇을 만들고 토큰을 붙여넣습니다.
   - 그다음 내 봇에게 아무 메시지나 보내면 chat ID를 자동으로 찾아 저장합니다.
3. **`register_task.bat` 더블클릭**: 매일 오전 9시 자동 실행이 등록됩니다.
   - 시간을 바꾸려면 명령창에서 `register_task.bat 08:30`처럼 실행합니다. 삭제는 `unregister_task.bat`.
   - 9시에 PC가 꺼져 있었으면 다음에 켜질 때 바로 실행됩니다.

지금 바로 메시지를 받아보려면 `run_daily.bat`을 더블클릭하세요.

**Mac/Linux**: `./setup.sh` 하나로 설치, 텔레그램 연결, 매일 9시 cron 등록까지 됩니다.

### 문제가 생기면
```bat
.venv\Scripts\python.exe -m apt_watcher doctor
```
.env, 텔레그램, 네이버 접속, 단지별 조회를 차례로 점검합니다. ❌가 나온 출력을 그대로 공유해 주세요.

## 2. 사용법

```bash
# (명령창에서 apt-watcher 폴더로 이동 후. Windows는 python 대신 .venv\Scripts\python.exe)
python -m apt_watcher status   # 지금 바로 조회해서 화면에 출력 (첫 실행 시 단지번호 자동 검색·저장)
python -m apt_watcher daily    # 지금 점검하고 텔레그램으로 '급매 있음/없음' 메시지 발송
python -m apt_watcher loop     # 켜두면 매일 9시(daily_summary_hour)에 자동으로 daily 실행
```

**메시지 예시**
```
[🔥 급매 있음 (1건) — 12/08 일일 점검]
■ 송파레미니스1단지 (전용 83~86㎡)
  🔥 급매 1건 | 매물 6건
  - 저층: 최저 14억 8,000 (1건)
  - 중층: 최저 15억 5,000 (2건)
  - 고층: 최저 15억 (3건)
  🆕 • [고층] 15억 | 103동 18/25층 | 전용84.97㎡(112A) 남향
    사유: 고층 기존 최저가 16억보다 1억원 저렴
    OO공인 | 확인 20261208
    https://new.land.naver.com/complexes/...
■ 감일파크센트레빌 (전용 83~86㎡)
  급매 없음 | 매물 3건
  ...
```
급매가 없으면 제목이 `✅ 급매 없음 — 12/08 일일 점검`입니다. 🆕는 어제 메시지 이후 새로 잡힌 급매입니다.
조회에 실패한 단지가 있으면 제목에 `⚠️조회실패`가 붙습니다.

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

## 4. 하루 1번 자동 실행 (매일 오전 9시)

- Windows: `register_task.bat` (위 설치 3단계)
- Mac/Linux: `setup.sh`가 cron에 등록 (`0 9 * * * … apt_watcher daily`)
- 또는 `python -m apt_watcher loop` 실행 후 창을 켜두기

※ PC가 절전 모드면 실행되지 않습니다. 실행 기록은 `apt_watcher.log`에서 확인할 수 있습니다.

**매시간 점검으로 되돌리려면:** `watchlist.yaml`에서 `notify_mode: instant`로 바꾸고 `run`을 매시간 예약하세요.
그러면 새 급매는 바로 알리고, 9시 요약도 계속 보냅니다.

## 5. 문제 해결

- **네이버 접속 실패** → 회사망·VPN·해외 IP에서는 차단될 수 있습니다. 집 인터넷에서 실행하세요.
  인증 토큰을 못 받으면 자동으로 모바일 사이트(m.land)로 재시도합니다.
  그래도 실패하면 `.venv\Scripts\python.exe -m playwright install chromium`을 다시 실행하세요.
- **단지 검색 실패** → 네이버 부동산에서 단지를 열면 주소창이 `new.land.naver.com/complexes/12345`처럼 바뀝니다.
  그 번호를 `watchlist.yaml`의 `complex_no`에 넣으세요.
- **429 오류** → 요청이 많아 일시 차단된 상태입니다. 자동으로 대기 후 재시도합니다. `request_delay_sec`를 늘리세요.
- **단지 검색이 엉뚱한 단지로 됨** → `search` 명령으로 정확한 단지번호를 확인한 뒤 `watchlist.yaml`의 `complex_no`에 직접 넣으세요.
- 로그: `apt_watcher.log`, 매물 이력 DB: `data/apt_watcher.db`

## 테스트

```bash
pip install pytest && python -m pytest -q
```
