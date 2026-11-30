# real-estate-weekly

서울 25개 구의 국토교통부 아파트 **매매·전세·월세** 실거래를 비교하는 CEO 주간 HTML 보고서 스킬입니다.

최근 3개월 비교표, 52주 추이, 지표별 상승·하락 각 5개 구와 표별 3줄 요약을 만듭니다. 경제연구소형 보고서 편집을 참고하며, 특정 연구기관의 공식 발행물이 아닙니다.

## 보고서 구성

- 기준 주간, 자료 추출 시각, 핵심 관측 결과와 담당 조직의 확인 과제
- 매매·전세·월세별 서울 25개 구 비교표 3개: 최근 3개월 변화율, 최근 주간 변화율, 4주·해당 주 거래 건수
- 가격 상위 5개·하위 5개 구의 52주 그래프: 매매·전세·월세별 2개 패널, 총 6개. 최신 가격으로 선정한 구의 추이만 표시하고 결측 구간은 선을 끊음
- 지표별 상승 상위 5개 구·하락 상위 5개 구를 분리한 순위표 6개
- 총 9개 표의 바로 아래 3개 문장 요약
- 산식, 표본 기준, 신고 지연·구성 효과 및 원문 출처

보고서는 네이비 중심의 절제된 HTML 형식이며 브라우저 인쇄 기능으로 PDF 저장이 가능합니다.

## 지표를 읽는 방법

**공식 주택가격지수가 아닌 실거래 표본 중앙값 통계입니다.** 거래된 단지·면적·층·계약 유형의 구성과 신고·정정 지연이 결과에 영향을 줍니다.

| 구분 | 비교 가격 |
|---|---|
| 매매 | 매매금액 ÷ 전용면적 |
| 전세 | 월세가 0인 거래의 보증금 ÷ 전용면적 |
| 월세 | (월세 + 보증금 × 4% ÷ 12) ÷ 전용면적 |

- 주간 변화율: **최근 4주 ㎡당 중앙값의 전주 대비 변화율**입니다. 두 4주 창은 3주가 겹칩니다.
- 현재·직전 비교 창에 각각 20건 이상이 있어야 합니다. 부족한 구는 `N/A`로 표시하고 순위에서 제외합니다.
- 월세의 연 4%는 비교용 고정 가정입니다. 법정 전환율이나 현재 시장 전환율이라는 의미가 아닙니다.
- 월간 표에는 최근 3개월만 표시합니다. 진행 중인 달은 전월 동일일수와 비교합니다.
- **그래프 선정은 상승률이 아닌 가격 수준 순위**입니다. 지표별 최신 4주 ㎡당 중앙값(최신 N≥20, 양수)으로 상위 5개·하위 5개 구를 선정합니다. 직전 창 표본 부족으로 상승률이 N/A여도 최신 가격이 유효하면 포함합니다. 동률은 구 이름순이며 유효 구가 10개 미만이면 상위 5개를 우선하고 하위는 중복 없이 남은 구만 표시합니다.
- 선정 구는 52주 전체에 고정됩니다. 그래프는 각 구·지표 최초 유효 주=100이며 가격 수준 자체를 나타내지 않습니다. 패널별 세로축이 다르고 범례에 최신 가격·단위·N을 표시합니다.
- 그래프 선은 선명한 파랑·선홍·초록·보라·주황 5색과 서로 다른 점선 패턴을 함께 사용해 화면과 인쇄에서 구분하기 쉽게 합니다.
- 순위는 반올림 전 변화율로 정렬합니다. 양수만 상승, 음수만 하락에 포함하며 5개 미만이면 실제 개수만 제시합니다.

자세한 기준은 [방법론](references/methodology.md)을 확인하세요.

## 준비물

1. Python 3.12 이상
2. [공공데이터포털](https://www.data.go.kr/) 인증키
3. 아래 두 서비스의 활용승인
   - [국토교통부 아파트 매매 실거래가 자료](https://www.data.go.kr/data/15126469/openapi.do)
   - [국토교통부 아파트 전월세 실거래가 자료](https://www.data.go.kr/data/15126474/openapi.do)
4. 보고서를 작성·검토할 Codex 등 스킬 실행 환경

데이터 수집·계산 스크립트는 MCP 없이도 실행됩니다. 기존 `real-estate-mcp`가 있으면 단건 조회 확인에 함께 사용할 수 있습니다.

## 설치

### Codex 스킬로 설치

터미널에서 사용자 스킬 폴더에 저장소를 복제합니다. 같은 이름의 스킬이 이미 있다면 기존 파일을 먼저 확인하세요.

```bash
git clone https://github.com/jinseok1121/real-estate-weekly.git ~/.codex/skills/real-estate-weekly
```

또는 저장소를 원하는 폴더에 복제한 뒤 루트의 `SKILL.md`, `agents`, `scripts`, `references`, `assets`를 `~/.codex/skills/real-estate-weekly/`에 함께 배치합니다. 이후 스킬을 사용할 새 대화나 다음 턴에서 호출합니다.

### Python 환경 준비

저장소 폴더에서 실행합니다.

```bash
python -m venv .venv
```

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

macOS / Linux:

```bash
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

`.env`를 열어 `DATA_GO_KR_API_KEY=` 뒤에 본인의 인증키를 입력합니다. 환경변수 `DATA_GO_KR_API_KEY`를 사용해도 됩니다. 실제 인증키를 커밋하거나 README·보고서에 넣지 마세요.

키는 환경변수, 작업 폴더 `.env`, 스킬 폴더 `.env`, 기존 `real-estate-mcp/.env` 순으로 찾습니다.

## 사용법

Codex에서 다음처럼 요청합니다.

```text
$real-estate-weekly로 이번 주 CEO 보고용 서울 아파트 실거래 주간 보고서를 만들어줘.
```

날짜를 지정할 수도 있습니다.

```text
$real-estate-weekly로 2026년 11월 23일 발행 주차의 보고서를 만들어줘.
```

기준일이 속한 주의 월요일을 보고일로 삼고, 직전 월요일~일요일 계약분을 대상으로 합니다. 예를 들어 2026-11-23 보고일은 2026-11-16~22 계약 주간입니다. 과거 날짜로 재생성해도 원자료는 실제 조회 시각의 신고·정정 상태를 반영합니다.

### 스크립트로 수집·초안 생성

아래는 Windows PowerShell 예시입니다. macOS/Linux에서는 Python 경로를 `.venv/bin/python`으로 바꾸면 됩니다.

```powershell
# 작업 폴더는 결과와 캐시를 둘 위치입니다.
.\.venv\Scripts\python.exe scripts/weekly.py collect --workspace ./workspace --date 2026-11-23

.\.venv\Scripts\python.exe scripts/weekly.py build `
  --dataset ./workspace/real-estate-weekly/reports/2026-11-23/dataset.json
```

`--date`를 생략하면 한국시간 기준 가장 최근 월요일을 사용합니다. `--workspace` 기본값은 현재 작업 폴더이며, `REAL_ESTATE_WEEKLY_WORKSPACE` 환경변수로 변경할 수 있습니다.

최초 수집은 52주 그래프와 비교 창을 만들기 위해 3개월보다 긴 과거 자료를 받습니다. 모든 페이지를 검증하므로 수백 회의 API 요청이 발생할 수 있습니다. 이후 캐시를 재사용합니다.

```powershell
# 요청 오류가 발생하면 캐시에서 이어 수집합니다.
.\.venv\Scripts\python.exe scripts/weekly.py collect --workspace ./workspace --date 2026-11-23 --concurrency 1
```

인증·할당량·네트워크 오류가 남으면 최종 발행을 차단합니다. 원자료의 실제 표본 부족과 수집 실패를 구분합니다. `--max-requests` 기본값은 1,200회이며 상한에 도달해도 성공한 캐시는 보존됩니다.

## 5color 검토와 최종 발행

BLACK이 작성하고 RED(논리), SILVER(부동산 통계), BLUE(편집·독자 신뢰), GOLD(CEO 독자)가 검토합니다.

- 네 평가자가 **각각 9.5점 이상**이어야 합격입니다.
- 최초 평가를 포함해 **총 3회**, 수정은 최대 2회입니다.
- 평균으로 미달을 덮거나 점수를 맞춰 쓰지 않습니다.
- 3회 후 미달이면 초안으로 남깁니다.
- 현재 데이터·요약·템플릿의 해시와 검토 기록이 일치해야 최종본을 생성합니다.

`build`는 초안 HTML과 `notes.json`, `analysis.json`, `review-target.json`을 만듭니다. 스킬 실행자가 표별 3줄 요약을 수정하고 실제 렌더링·수치 검토를 수행한 뒤 `reviews.json`을 작성합니다. 스크립트가 자동으로 9.5점을 부여하는 구조가 아닙니다.

```powershell
.\.venv\Scripts\python.exe scripts/weekly.py build `
  --dataset ./workspace/real-estate-weekly/reports/2026-11-23/dataset.json `
  --notes ./workspace/real-estate-weekly/reports/2026-11-23/notes.json `
  --reviews ./workspace/real-estate-weekly/reports/2026-11-23/reviews.json `
  --final
```

평가자 역할과 검토 기록 형식은 [5color 검토 지침](references/5color-review.md)에 있습니다. 점수는 참고 평가이며 외부 전문가 인증이나 통계적 정확도의 보증이 아닙니다.

## 매주 목요일 실행

이 저장소를 설치하는 것만으로 자동 실행이 예약되지는 않습니다. Codex 자동화 등 실행 환경에서 **Asia/Seoul, 매주 목요일 16:00**으로 예약하고 다음 작업을 지정합니다.

```text
$real-estate-weekly로 지난주 서울 아파트 매매·전세·월세 실거래 보고서를 작성한다.
최근 3개월 비교표와 상승·하락 각 5개 구를 제공한다.
52주 그래프는 지표별 최신 가격 상위·하위 각 5개 구만 선명한 5색과 서로 다른 선 패턴으로 표시한다.
모든 표 아래 3줄 요약을 붙이고 5color 검토는 총 3회 이내로 수행한다.
각 평가자 9.5점 이상인 경우만 최종본으로 저장한다.
```

자동 실행 환경에서도 로컬 파일·네트워크·인증키 접근이 가능해야 합니다. CEO에게 이메일·메신저 발송은 이 스킬에 포함되지 않습니다.

## 파일 구조와 검증

```text
real-estate-weekly/
├── SKILL.md
├── agents/openai.yaml
├── assets/report.html
├── references/methodology.md
├── references/5color-review.md
├── scripts/weekly.py
├── scripts/test_weekly.py
├── requirements.txt
└── .env.example
```

```bash
python scripts/test_weekly.py -v
```

검증에는 합성 데이터를 사용하며 실제 거래자료로 표시하거나 합격 최종본으로 발행하지 못하도록 검사합니다. 9개 검사는 API 전체 페이지, 기간·표본·상승률 순위, 가격 수준 상·하위 선정·동률·중복 제외, 6개 그래프 패널, 월세 환산식, 결측 선 분리 및 3회 검토 제한을 확인합니다.

인증키, 원자료, 캐시, 생성 보고서 및 개인 환경 설정은 저장소에 포함하지 않습니다.
