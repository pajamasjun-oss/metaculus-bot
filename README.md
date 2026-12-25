# Study 9 — Metaculus 예측 봇 (FutureEval 봇 대회)

> Python 은 이 폴더 안(`.tools/`, `.venv/`)에만 설치되어 있고 PATH 는 건드리지 않았습니다.

확인일: **2026-12-22** (공식 페이지를 직접 읽어 정리. 바뀔 수 있으니 시즌 시작 전 다시 확인)

---

## 1. 대회 한눈에 보기

| 항목 | 내용 | 출처 |
|---|---|---|
| 정식 시즌 대회 | 시즌당 상금 **$50,000**, 연 3회(**1월·5월·9월** 시작), 약 4개월, 300~400문항 | [참가 안내](https://www.metaculus.com/futureeval/participate/), [자료 페이지](https://www.metaculus.com/notebooks/38928/ai-benchmark-resources/) |
| 지금 진행 중인 시즌 | Fall 2026: **2026-09-28 ~ 2027-01-06**, 상금 $50,000, 306문항, ID `33121` (`fall-futureeval-2026`) | [대회 페이지](https://www.metaculus.com/tournament/fall-futureeval-2026/) |
| 2027 봄 시즌 | **아직 공지 없음** (12-22 기준 검색 결과 없음). 가을 시즌이 1월 6일에 끝나므로 1월 초·중순 시작이 유력. 공지되면 대회 ID 를 확인해 `SEASON_TOURNAMENT_ID` 에 입력 | [대회 목록](https://www.metaculus.com/tournaments/?search=futureeval) |
| 등록 마감 | **별도 마감 없음.** 봇 계정만 있으면 언제든 참가. 다만 늦게 들어오면 놓친 문항이 0점이라 불리 ("남은 문항이 50개 이상이면 늦지 않음") | 자료 페이지 |
| MiniBench | 2주 단위, 약 60문항, 상금 **$1,000**. 격주 월요일 새 라운드. 문항 대부분은 첫 주에 열림. 프로젝트 ID 는 항상 `minibench`. **따로 가입 없음**: 봇이 `minibench` 에 예측하면 참가. 지금 라운드 = 2026-12-14 ~ 2027-01-01 | [MiniBench](https://www.metaculus.com/tournament/minibench/) |
| 테스트 공간 | `bot-testing-area` (점수 없음, 모든 문항 유형 1개씩) | 자료 페이지 |

### 상금 분배 방식
- 문항마다 **Peer 점수**(다른 봇들과 비교한 점수)를 받고, 합계를 **제곱**한 값에 비례해 상금을 나눔. 합계가 음수면 상금 0.
- 예측하지 않은 문항은 **0점** → 모든 문항에 빠짐없이 답하는 게 중요.
- FutureEval 은 "spot" 점수: **문항이 닫히기 직전 마지막 예측만** 계산.
- $50 미만 상금은 지급하지 않고 상위자에게 재분배.
- MiniBench 상금도 정식 시즌 상금과 **같은 시점(연 3회)** 에 지급.
- 출처: [점수 FAQ](https://www.metaculus.com/help/scores-faq/#tournament-scores)

### 시간 제한
- 문항은 **무작위 시각에 열리고 약 3시간 동안만** 열려 있음. 여러 문항이 동시에 열릴 수 있음(보통 5개 이하, 많으면 10개).
- 그래서 **30분마다 실행**해야 함. GitHub 자체 예약은 믿을 수 없어서(2026-12-22~23 실측: 58시간 동안 5회, 간격 최대 7.7시간) **이 PC 의 작업 스케줄러가 주 실행**, GitHub 예약은 예비(아래 'PC 자동 실행').

---

## 2. 꼭 지켜야 할 규칙

1. **상금 대상 봇은 1인당 1개.** 처음 만든 봇이 "주(primary) 봇"이고, 추가 봇은 자동으로 "보조(secondary)" 가 되어 상금·순위에서 빠짐. 여러 계정으로 우회하면 전부 실격.
2. **사람이 끼어들면 안 됨.** 봇이 API 로 직접 예측·댓글을 달아야 함. 사람이 결과를 보고 고쳐서 다시 돌리거나, 예측값을 손으로 옮기는 것 금지. 테스트는 닫힌 문항이나 `bot-testing-area` 에서만.
   → 열려 있는 문항에서 결과를 보고 다시 돌리지 말 것. 코드는 고쳐도 되지만 그건 **다음 문항부터** 적용.
3. **예측마다 비공개 댓글(근거)을 남겨야 함.** 템플릿이 자동 처리.
4. **상금을 받으려면** 봇 작동 설명(또는 코드)을 제출하고, Metaculus 직원의 점검(코드 보여주기·새 문항 시연·질문 답변)에 동의해야 함. 시즌 중 큰 변경도 설명에 포함. 시즌 끝 **설문 응답 필수**.
5. 커뮤니티 예측을 그대로 베끼면 안 됨. 다른 예측시장 가격을 참고하는 건 허용. 봇을 위해 다른 플랫폼에 문항을 만드는 건 위반.
6. 3명 이상 회사가 운영하는 상업 봇은 코드 비공개면 상금 불가 → 개인 취미 참가라 해당 없음.

출처: [자료 페이지](https://www.metaculus.com/notebooks/38928/ai-benchmark-resources/), [대회 공통 규칙](https://www.metaculus.com/tournament-rules/) (2025-06-13 개정본)

---

## 3. 한국 거주자 수상 조건

- **참가 자격**: 미국 제재국(러시아·쿠바·북한 등)만 상금 불가. **한국은 제한 없음.**
- **세금 서류**: 상금 수령 시 **IRS Form W-8BEN**(미국 외 거주자용) 제출 필요. 신분 확인, 국적·거주지 확인도 요구.
- **지급 방법**: 결제 대행사 **Ramp 를 통한 은행 송금**만 가능(PayPal·Wise 없음). Ramp 지원 국가 목록에 **한국(KRW 송금, USD SWIFT 송금) 모두 포함** 확인.
  → 한국 은행 계좌로 받을 수 있음. 외화(USD) 입금이면 해외 송금 수수료가 붙을 수 있음.
- **세금·수수료는 받는 사람 부담.** 한국에서는 기타소득 등으로 신고가 필요할 수 있음 → 수상 시 세무 확인 필요(이 README 는 세무 조언이 아님).
- **지급 시점**: 시즌 문항이 모두 해결된 뒤 → 설문 → 검증 → Ramp 로 청구 → 송금. 대략 시즌 종료 후 **1~3개월**.
- **연락 기한**: 수상 안내 메일에 답하지 않으면 상금이 몰수될 수 있음(규칙상 최대 180일, 자료 페이지 안내는 30일). **봇 계정 만들 때 쓰는 이메일을 꼭 확인할 것.**

---

## 4. 무료 LLM 사용료 / 검색 도구

| 항목 | 방식 |
|---|---|
| LLM 사용료 | OpenAI·Anthropic·Google 이 기부한 크레딧을 **Metaculus 가 OpenRouter 키 형태로 지급**. [참가 신청서](https://forms.gle/aQdYMq9Pisrf1v7d8) 첫 부분(필수 3문항)을 작성하면 크레딧 신청도 같이 됨. 가을 시즌 신청은 마감(12-24 확인), 다음 시즌 시작 몇 주 전 재개 예정. 참가 신청서는 **시즌마다 다시** 제출. 참가 안내에는 "MiniBench 에서 실력을 증명한 비상업 봇"에 지급한다고 적혀 있음 |
| 금액 | 정해진 금액 공지 없음. 2026 가을부터 처음 약 **$100** 지급 후, **처음 참가한 MiniBench** 성적이 평균 이상이면 추가 지급(오픈소스 봇은 2.5배). 봇 운영비는 보통 문항당 $0.10~$3 |
| 남은 크레딧 확인 | OpenRouter 키 정보의 `limit_remaining` 값(예: 90 = $90 남음) |
| AskNews (뉴스 검색) | 등록된 봇 제작자는 **무료**(월 1,000회, 시즌 4,000회). 봇과 같은 이메일로 [AskNews](https://my.asknews.app) 가입 → contact@asknews.app 에 봇 이름·이메일·이름·LinkedIn·소속(개인) 보내기 → API 키 발급. 시즌마다 갱신 |
| 그 외 | Perplexity·Exa 는 유료(지원 없음) |

> 주의: 2026 여름에 OpenAI 크레딧이 다른 회사보다 빨리 소진된 적이 있음. 그래서 봇은 모델을 환경변수로 바꿀 수 있게 만들어 둠.

---

## 5. 이 봇의 구조

공식 템플릿([metac-bot-template](https://github.com/Metaculus/metac-bot-template), 2026-12-02 버전) + `forecasting-tools` 0.3.x 를 그대로 쓰고, `bot.py` 에서 아래만 덧붙였습니다. 템플릿 원본 `main.py` 는 건드리지 않아 공식 업데이트를 받기 쉽습니다.

1. **검색**: AskNews 키가 있으면 AskNews, 없으면 OpenRouter 웹검색 모델(Claude Haiku 5.5 `:online`, 저렴). 검색이 실패하면 다른 모델로 재시도, 그래도 실패하면 검색 없이 예측(질문을 통째로 놓치지 않기 위해).
2. **예측 3개 모델의 중간값**: Claude Sonnet 5.6 · GPT-6.2 Sol · Gemini 4 Neon 에게 각각 예측을 받아 중간값(이진 문항)/분포 결합(수치·선다형). 2026 여름 공개 봇 최고 순위(14위) 방식에서 착안.
3. **안전 장치**
   - 개별 예측의 60% 이상이 성공해야만 제출. 아니면 **그 문항은 제출하지 않음**(이상한 값 제출 방지).
   - 확률은 1%~99% 로 제한(템플릿 기본).
   - **퀀트 모듈**(`quant.py`): 주가·지수·선물·환율·금리·스프레드·VIX 질문이면 무료 시세(Yahoo, FRED)로 과거 일별 움직임을 2만 번 재조합해 목표일 값의 분포를 계산 → 조사 자료에 붙이고, 최종 제출 분포에 50% 섞음. 과거 37문제 백테스트: 단독으로 봇 100여 개 중간값과 동급, 50:50 혼합이 가장 좋음.
   - **원본 직접 읽기**(`sources.py`): 문제에 적힌 출처(통계표·발표문·PDF)를 열어 핵심 사실과 인용문을 뽑음. 인용문이 원문에 실제로 있는지 코드로 확인하고 없으면 버림. 접속 차단·robots.txt 는 우회하지 않음. 무료 연습(2026-12-24): 서로 다른 사이트의 약 2/3 를 읽음(처음 보는 110곳 중 67%). 점수 효과는 아직 측정 전.
   - **예측시장 조회**(`markets.py`): 질문마다 Kalshi(실제 돈)·Manifold(가짜 돈)에서 같은 사건의 열린 시장을 찾아 가격·거래량·판정 규칙을 조사 자료에 붙임. 과거 봇 질문의 약 19%에 쓸 수 있는 시장이 있었음([분석 11장](docs/analysis-2026-12-22.md)). Polymarket 은 한국 접속 차단이라 쓰지 않음.
   - **판정 기준 확인 단계**: 자료 조사 후, 예측 전에 별도 AI가 판정 기준(기준 숫자·단위·마감일·출처)과 최신 값·현상 유지 시 결과·함정을 정리해 조사 자료 끝에 붙임 → 모든 예측 AI가 같이 봄.
   - **확률 보정(극단화)**: 예/아니오 질문은 3개 모델 중간값을 양 끝 쪽으로 약하게 밀어서 제출(`EXTREMIZE_K=1.15`, 예: 20%→17%, 80%→83%). 근거: [과거 질문 분석](docs/analysis-2026-12-22.md).
   - 한 문항이라도 실패하면 실행 결과를 "실패"로 표시 → **GitHub 이 저장소 주인에게 실패 메일 발송**(알림).
   - 실행 요약(예측한 문항 링크, 오류)은 Actions 실행 화면의 Summary 에, 상세 리포트는 Artifacts(30일 보관)에 남음.
   - `--dry-run` 이면 예측만 하고 제출 안 함.
4. **모드**: `minibench`(연습, 기본값) / `seasonal`(정식 시즌) / `tournament`(둘 다) / `test_questions`(테스트 공간).

### 새 방식: 스스로 조사하는 봇 (`agent.py`, 2026-12-25, 기본 꺼짐)

`AGENT_MODE=on` 이면 Claude Fable 5.2 와 Gemini 4 Neon 이 각자 검색 → 원문 읽기 → 부족한 점 찾기 → 다시 검색을 반복한 뒤 예측하고, 두 답을 합침.

- 이유: 같은 모델끼리 비교한 Metaculus 자체 봇 43쌍에서 43번 모두 이 방식이 점수가 높았음(`analysis/agent_vs_simple.py`). 우리 봇에서의 효과는 아직 측정 전.
- AI 선택 근거: 같은 회차에서 Metaculus 최상위 자체 봇과 비교한 점수 차이(`analysis/expected_performance.py`). 최신 모델은 1~2회 성적뿐이라 확실하지 않음.
- 도구: 검색 서비스 2개 동시 사용(OpenAI 자체 검색, Parallel. 하나가 실패하면 Exa 가 대신함), 웹페이지·PDF·CSV 열기, 예측시장 가격, 가격 시뮬레이션, 계산기. 모두 읽기 전용.
- 계산기(`calc.py`): AI 가 쓴 짧은 계산식을 따로 분리해 실행. 파일·인터넷·API 키에 접근할 수 없고 8초·500MB 에서 멈춤. 시험: `python tests/test_calc.py`
- 확률 보정(`EXTREMIZE_K`, `MC_SHARPEN_A`)은 이 방식에서 끔. 켜려면 `AGENT_EXTREMIZE_K`, `AGENT_MC_SHARPEN_A`.
- 한도(모델 하나, 질문 하나당): $0.45, 14단계, 9분. 한도에 닿으면 그때까지 찾은 자료로 답함. 조사가 고장 나거나 잔액이 $3 미만이면 모은 자료로 한 번에 답하는 방식으로 바뀜.
- 조사 과정은 `reports/agent_*.json` 에 남음. 무료 고장 시험: `python tests/test_agent.py`

### 파일
| 파일 | 역할 |
|---|---|
| `bot.py` | 우리 봇(실행 진입점) |
| `agent.py`, `calc.py` | 새 방식의 조사 반복, 계산기 |
| `quant.py`, `markets.py`, `sources.py` | 퀀트 모듈, 예측시장 조회, 원본 읽기 (`python quant.py`, `python markets.py`, `python sources.py 주소` 로 단독 시험) |
| `main.py`, `bot_helpers.py`, `main_with_no_framework.py`, `integrations/` | 공식 템플릿 원본 |
| `.github/workflows/run_bot_on_tournament.yaml` | 대회 예측 실행 (예비용: GitHub 예약은 몇 시간에 한 번만 돎) |
| `.github/workflows/test_bot.yaml` | 수동 테스트(테스트 공간) |
| `.github/workflows/review_bot.yaml` | (선택) 해결된 문항 성적 리뷰, 기본 꺼짐 |
| `.env` | 내 PC 용 키 보관(**커밋 안 됨**, `.gitignore` 처리) |
| `run_local.ps1` | 내 PC 에서 실행(이 폴더 Python 사용) |
| `docs/TEMPLATE_README.md` | 템플릿 원래 설명서 |

### 내 PC 에서 실행
```powershell
.\run_local.ps1 --mode test_questions --dry-run
```
`.env` 에 `METACULUS_TOKEN`, `OPENROUTER_API_KEY` 를 먼저 넣어야 합니다.

### 설정(환경변수 / GitHub Variables)
| 이름 | 기본값 | 설명 |
|---|---|---|
| `BOT_MODE` (GitHub 변수) | `minibench` | 자동 실행 모드. 1월 시즌 시작 시 `tournament` 로 변경 |
| `BOT_ENABLED` (GitHub 변수) | (없음=켜짐) | `false` 면 예약·외부 타이머 실행 모두 정지 (사람이 직접 누른 실행만 됨) |
| `SEASON_TOURNAMENT_ID` | forecasting-tools 기본값(현재 가을 33121) | **봄 시즌 ID 공지되면 입력** |
| `FORECAST_MODELS` | 위 3개 모델 | 쉼표로 구분 |
| `PREDICTIONS_PER_MODEL` | 1 | 모델당 예측 횟수 |
| `QUANT_MODEL` | claude-sonnet-5.6 | 퀀트 모듈이 질문을 해석할 모델(`off`=끔) |
| `QUANT_WEIGHT` | 0.5 | 숫자 질문 제출 분포에서 퀀트 결과 비중 |
| `SOURCES_MODEL` | claude-sonnet-5.6 | 원본 직접 읽기 모델(`off`=끔). 날짜가 있는 목록은 월별·일별 건수를 코드로 세어 함께 보여줌. 질문당 약 $0.05 |
| `AGENT_MODE` | off | on = 스스로 조사하는 새 방식 |
| `AGENT_MODELS` | claude-fable-5.2, gemini-4-neon | 새 방식에서 쓸 모델 |
| `AGENT_MAX_USD` | 0.45 | 모델 하나가 질문 하나에 쓸 최대 금액 |
| `AGENT_EFFORT` | medium | 새 방식의 생각하는 양(off=모델 기본값) |
| `SEARCH_ENGINES` | openai,parallel,exa | 새 방식의 검색 서비스. 앞 2개를 함께 쓰고 나머지는 예비 |
| `GEMINI_EFFORT` | low | Gemini 의 생각하는 양(low/medium/high, off=모델 기본값). off 로 두면 비용의 약 절반을 차지 |
| `MARKETS_MODEL` | claude-haiku-5.5 | 예측시장 조회 모델(`off`=끔). 질문당 약 1원 |
| `MARKET_SOURCES` | `kalshi,manifold` | 조회할 예측시장 |
| `FORECAST_MAX_TOKENS` | 24000 | 예측 AI 답변 길이 상한(OpenRouter 미리 잡는 금액 제한). 측정 최대 약 1.1만 |
| `QUESTION_CONCURRENCY` | 2 | 동시에 예측하는 질문 수 |
| `RESOLUTION_CHECK_MODEL` | claude-sonnet-5.6 | 판정 기준 확인 단계 모델(`off`=끔). 질문당 약 2~3센트 |
| `MC_SHARPEN_A` | 1.15 | 옛 방식 전용. 객관식 확률 보정 세기(1.0=끔). 과거 3시즌 모두 개선 |
| `EXTREMIZE_K` | 1.15 | 옛 방식 전용. 예/아니오 확률 보정 세기(1.0=끔). 과거 3시즌 모두에서 1.15가 점수 개선. MiniBench 결과 보고 조정 |

### PC 자동 실행 (주 실행)
- Windows 작업 스케줄러의 **`MetaculusBot`** 작업이 30분마다(매시 08·38분) `scheduled_run.py` 를 창 없이 실행. 기본 `minibench`, `.env` 의 `BOT_MODE` 로 변경.
- 기록: `logs/local_날짜.log` (60일 보관)
- **고장 알림**(`alerts.py`): 제출 실패, 조사 실패, 시간 초과, 시작 실패 2회 연속, 잔액 $5 이하, 2시간 이상 실행 공백이면 화면에 안내 창을 띄우고(방해 금지 모드에서도 보임) `logs/ALERTS.log` 에 기록. 같은 알림은 6시간에 한 번. PC 가 꺼져 있는 동안에는 알릴 수 없음(다시 켜진 뒤 알림). 시험: `python alerts.py`
- **자동 시작**: `MINIBENCH_START_AFTER`(기본 2026-12-20) 이후에 시작한 MiniBench 라운드에만 참가. 그 전 라운드면 아무것도 하지 않고 끝남. 라운드 정보를 못 읽으면 예측하지 않음.
- **예비(GitHub)**: 타이머 실행은 열린 지 60분 넘은 문제만 맡음(`MIN_OPEN_MINUTES`). PC 와 같은 문제에 비용을 두 번 쓰지 않기 위함.
- 켜기: `Enable-ScheduledTask MetaculusBot` / 끄기: `Disable-ScheduledTask MetaculusBot` (또는 이 폴더에 `PAUSE` 파일 만들기)
- Windows 에 **로그인된 상태**에서만 돎(화면 꺼짐·잠금은 괜찮음). 재부팅 후에는 로그인해야 다시 시작.
- GitHub 의 `BOT_ENABLED=false` 는 PC 실행을 멈추지 **않음**.

### 외부 타이머 (cron-job.org, 무료) — 지금은 안 씀, PC 를 못 쓸 때의 대안
- 30분마다 `POST https://api.github.com/repos/pajamasjun-oss/metaculus-bot/actions/workflows/run_bot_on_tournament.yaml/dispatches`
- 본문: `{"ref":"main","inputs":{"source":"timer"}}`
- 헤더: `Accept: application/vnd.github+json`, `Authorization: Bearer <GitHub 토큰>`
- 토큰은 이 저장소 하나에 **Actions 쓰기** 권한만 준 fine-grained 토큰. 채팅·문서·커밋에 적지 말 것. 만료일이 지나면 봇이 멈추므로 날짜를 기록해 둘 것.

---

## 6. 진행 상황 / 남은 일

- [x] 공식 규칙·일정·지급 조건 확인 (이 문서)
- [x] 템플릿 기반 봇 + 안전장치 + 자동 실행 설정 작성
- [x] 키 없이 실패 처리 확인(가짜 토큰 → 제출 0건, 실패 표시)
- [x] 봇 계정 `study9-bot` 생성(주 봇), 참가 신청서 제출 (2026-12-22, 크레딧 신청은 마감 중이라 다시 열리면 신청)
- [x] 개인 OpenRouter 키($10 충전, 테스트용)로 PC 시험 → 3문제 성공, 비용 절감(문제당 약 $0.11)
- [x] 공개 저장소 https://github.com/pajamasjun-oss/metaculus-bot , Secrets 2개 등록, 자동 실행은 `BOT_ENABLED=false` 로 일시 정지
- [x] GitHub 서버에서 `bot-testing-area` 실제 제출 성공(3문제, 3분 26초) — 이진·수치·개수형 확인
- [x] 과거 질문 분석(종류별 비율, 봇들이 점수를 잃는 곳) → 개선 우선순위 결정 ([분석](docs/analysis-2026-12-22.md))
- [x] 실전 전 점검 (2026-12-23): 테스트 공간에서 5종류(예/아니오·숫자·개수·객관식·날짜) 모두 제출 성공. 잔액이 적을 때 OpenRouter 가 동시 요청을 거절(402)하는 문제를 찾아 답변 길이 상한 + 동시 2문제로 수정
- [ ] 1월 **새 MiniBench 라운드 시작일**에 맞춰 첫 MiniBench 참가 (크레딧 보너스는 *처음 참가한 MiniBench 1회* 성적으로 결정되므로, 끝나가는 라운드에 들어가지 않음)
- [ ] 1월 시즌 등록(아래 체크리스트)

## 7. 1월 시즌 등록 준비 목록

1. [ ] 봇 계정이 **주(primary) 봇**인지 확인 (Settings → My Forecasting Bots)
2. [ ] 참가 신청서 작성 완료 + LLM 크레딧 받음 (`limit_remaining` 확인)
3. [ ] AskNews 무료 키 신청·발급 → GitHub Secret `ASKNEWS_API_KEY` (또는 `ASKNEWS_CLIENT_ID`/`ASKNEWS_SECRET`)
4. [ ] 테스트 공간에서 모든 문항 유형 무사고(**완료 2026-12-23**) → 1월 새 MiniBench 라운드에서도 무사고(모든 문항 제출, 실패 메일 0건)
5. [ ] 봄 시즌 공지 확인 → 대회 ID 를 GitHub 변수 `SEASON_TOURNAMENT_ID` 에 입력, `BOT_MODE=tournament`
6. [ ] `forecasting-tools` 새 버전 확인(시즌 바뀔 때 템플릿이 갱신됨) → `uv lock --upgrade-package forecasting-tools`
7. [ ] GitHub 실패 알림 메일이 오는지 확인 (GitHub → Settings → Notifications → Actions)
8. [ ] 봇 작동 설명 초안 작성(상금 수령 시 제출용 — 이 README 5장을 기반으로)
9. [ ] 수상 대비: 봇 계정 이메일 수신 확인, W-8BEN 준비 방법 숙지
10. [ ] Discord `build-a-forecasting-bot` 채널 / 자료 페이지 댓글 알림 구독(공지 확인용)

## 8. 비용·운영 메모
- **실측 (2026-12-22, 테스트 질문 3개)**: 검색을 Sonnet `:online` 으로 하면 문제당 약 $0.6 → Haiku `:online` 으로 바꾸니 문제당 약 **$0.11**. 처리 시간 문제당 1~2분.
- **실측 (2026-12-23, 판정 기준 확인·예측시장 조회 추가 후, 3문제 $0.6)**: 문제당 약 **$0.2**. 시즌 약 800문제면 약 $160. 가장 비싼 부분은 Gemini 4 Neon 이 숫자 질문에서 생각을 길게 하는 것(한 번에 약 $0.17).
- **OpenRouter 잔액은 넉넉히**: OpenRouter 는 실행 중인 요청마다 "최대로 나올 수 있는 비용"을 잔액에서 미리 잡아 두고, 합이 잔액을 넘으면 거절함(HTTP 402). 답변 길이 상한(`FORECAST_MAX_TOKENS`)과 동시 2문제로 줄였지만, 잔액은 최소 $10 이상 유지 권장.
- **알려진 한계 — 날짜 질문**: 템플릿이 10번째 백분위수 아래 10% 를 질문 범위 시작점까지 고르게 펴서, 이미 지난 날짜에 확률이 남음(예: 우크라이나 계엄 질문 10%). 지난 3시즌 봇 질문 785개 중 날짜 질문은 0개라 미룸.
- GitHub Actions: **공개 저장소는 무료 무제한**, 비공개 저장소는 월 2,000분 무료. 30분 간격이면 월 약 1,440회 실행이라 비공개로 하면 한도에 근접 → 비공개로 할 경우 간격을 늘리거나 공개 검토.
- GitHub 예약 실행은 몇 분~수십 분 늦을 수 있음(문항이 3시간 열려 있어 보통 문제없음). 공개 저장소는 60일간 커밋이 없으면 예약 실행이 자동 정지됨.
- 키는 절대 코드·문서·커밋에 쓰지 않음. 내 PC 는 `.env`, GitHub 은 Secrets.

## 9. 전략 (2026-12-22 합의)

### 상금 구조로 본 목표
Summer 2026 실제 순위표: 보이는 봇 189개 중 **41개(약 22%)가 상금**. 1위 $3,397 · 10위 $2,122 · 21위 $854 · 31위 $315 · 41위 $54.
공식 템플릿 봇(약 21~24위)과 같은 점수면 약 $700~850 → **버그 없이 꾸준히 = 상금권**. 첫 시즌 목표: 플러스 점수 + 30위권 + 실수 0.

### 차별화
1. 기본기: 3개 모델 중간값 + 검색 + 안전장치 (이미 구현)
2. **과거 질문 분석**으로 어디에 집중할지 데이터로 결정
3. **금융·숫자 질문 퀀트 모듈**: 과거 시세·변동성으로 범위 확률 계산, AI 는 특이 사건만 보정 (AI 는 숫자 질문에서 범위를 너무 좁게 잡는 경향)
4. 예측시장 가격: "정확히 같은 기준의 시장"을 찾는 것에 집중 (마감일·판정 기준 차이 보정) — **구현(2026-12-23)**, 효과는 실전 결과로 확인
5. 판정 기준 출처 확인 → 스스로 비판 반복(비용 큼, 나중에)

### 시험(백테스트) 원칙
- 평가 기준은 승률이 아니라 **로그 점수 + 보정**(70% 라고 한 것들이 실제로 70% 일어났나).
- **미래 정보 누출 주의**: AI 모델은 과거 질문의 결과를 이미 알 수 있음 → 과거 질문 백테스트는 모델 학습 시점 이후 결과가 나온 질문만, AI 가 결과를 아는지 먼저 확인.
- 퀀트 모듈은 과거 시세로 일반 백테스트 가능(누출 없음).
- **최종 채택은 보조 봇의 MiniBench 실전(모의투자)** 결과로. 한 번에 하나만 바꿈. 표본 수백 개 전엔 결론 보류.

## 참고 (2026 여름 결과, 개선 아이디어)
- 1위 laertes: 템플릿에서 출발한 개인 참가자. 예측↔비판 토론을 최대 5회 반복 + AskNews·웹 검색, 2회 결합.
- 공개 봇 최고(14위): 모델 3개 중간값 + 예측시장 가격 + 해결 출처 확인. ← 지금 봇은 "3개 중간값"까지 구현
- Metaculus 기본 봇(검색→5회 예측 평균)은 24위.
- 참가자들이 꼽은 최악의 실패 원인: **코드 버그** → 실패 시 제출 안 함 + 로그·알림 철저.
- 다음 개선 후보: ① 예측시장 가격(Polymarket·Manifold) 참고 ② 해결 출처 페이지 직접 확인 ③ 비판 단계 추가.
