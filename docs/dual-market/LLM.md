# LLM 에이전트 역할

LLM은 초안, 제안, 설명만 만든다. 계산, 한도 검사, 서명, 집행은 하지 않는다. 모든 출력은 결정론적 규칙을 통과해야 화면에 나가고, 주문은 사용자가 검토하고 서명해야만 등록된다.

## 설정 (환경변수만 사용)

| 변수 | 기본값 | 설명 |
|---|---|---|
| `HSK_LLM_PRIMARY_URL` | `https://generativelanguage.googleapis.com/v1beta/openai` | OpenAI 호환 기본 서버 |
| `HSK_LLM_PRIMARY_MODEL` | `gemini-flash-lite-latest` | 기본 서버 모델 |
| `HSK_LLM_API_KEY` | 없음 | 기본 서버 키. 파일, 로그, 응답에 쓰지 않는다. 비어 있으면 기본 서버를 건너뛴다 |
| `HSK_LLM_LOCAL_URL` | `http://127.0.0.1:8080/v1` | 로컬 서버(llama-server 등) |
| `OLLAMA_HOST` | `127.0.0.1:11434` | 기존 `/agent/ask`의 `LocalPlanner`가 쓰는 Ollama 주소 |

## 호출 순서와 보호 장치 (`backend/app/agent/llm.py`)

- 호출마다 `llm.ORDER[작업]` 순서(기본: 기본 서버 8초(Gemini 지연 실측: p50 2.2초, p90 5.1초, 최대 12.7초), 로컬 서버 10초, 규칙 결과). `ORDER`는 `llm.py`의 상수 하나이고 모든 호출부가 이것을 쓰므로, 작업을 로컬 우선으로 바꾸는 것은 한 줄 수정이다(예: `"monitor": ("local", "primary")`). 재시도 없음. 제한 시간은 연결, 헤더, 본문 수신 전체에 걸린 실제 경과 시간이다. 몇 바이트씩 천천히 보내는 서버도 제한 시간에 끊긴다. 응답의 `source`는 `gemini`, `local`, `rule`.
- 기본 서버가 429를 돌려주면 60초 동안(프로세스 전체) 기본 서버를 건너뛰고 바로 로컬 또는 규칙으로 간다. 건너뛴 호출은 실패 기록에 `cooldown`으로 남는다. 429가 아닌 오류는 쿨다운을 만들지 않는다.
- 모든 `httpx.Client`는 `trust_env=False`로 만든다. `HTTP_PROXY` 같은 환경변수 프록시를 타지 않는다.
- 동시 요청 1개(세마포어). 4개가 대기 중이면 바로 규칙 결과와 `busy: true`.
- LRU 캐시 256개, 키는 (작업, 정규화한 입력). 캐시가 맞으면 호출하지 않는다.
- 기관 호출은 `sensitive=True`로 표시하며 기본 서버로 나가지 않는다. 호스트가 `127.0.0.1`, `localhost`, `::1`인 URL로만 나가고, 그 밖의 URL이거나 기본 서버와 같은 서버이면 그 제공자를 건너뛰고 규칙 결과를 쓴다. 같은 서버인지는 scheme, 호스트 종류(`127.0.0.1`, `localhost`, `::1`은 같은 loopback), 포트(기본 포트 포함), 경로로 비교하므로 loopback 별칭으로 기본 서버에 민감 호출이 나가지 않는다. 상태 코드와 개수만 보낸다.
- 실패한 호출은 제공자, 오류 종류, HTTP 상태만 기록한다(`Reply.failures`, trace `AI_PROPOSAL.failures`). 키와 응답 본문은 기록하지 않는다. 200인데 본문이 비면 `EmptyContent`와 종료 사유(`length` 등)를 남긴다.
- `max_tokens`: intent 120, monitor 20, explain 160. intent와 monitor는 JSON schema 출력.

## 엔드포인트

| 엔드포인트 | 하는 일 |
|---|---|
| `POST /agent/intent {text}` | 규칙 파서 결과를 LLM 없이 `llmCalls: 0`으로 돌려주는 조건은 화이트리스트다. 파서가 읽은 토큰(WHSK/USDT, 쉼표가 천 단위 구분일 때만 허용하는 정수와 소수, `개`, `이상/이하`, 정수 `N시간`, 매수/매도 낱말, 부분 체결 허용/불가 표현, `주문/넣어줘/해줘/좀/부탁`, 그리고 기존 화면이 쓰는 `가격`, `빨리`, `싶어`, 조사, `안에/이내`)를 모두 지웠을 때 공백과 `.,!?·`만 남아야 한다. 수량, 가격, 한도, 시간은 각각 한 번만 나와야 하고, 지운 값이 파서 결과와 같아야 한다. 영어 수사(`2 thousand`), `5k`, `반`, 정정(`아 아니`, `수정`, `->`), 범위, `1,5시간`처럼 남는 글자가 있으면 LLM으로 간다. LLM이 실패하면 규칙 초안을 쓰되 파서가 채운 필드를 모두 `flagged`로 표시한다. LLM이 답하면 검증하고 규칙 결과와 대조해 `flagged`, `inferred`를 채운다. 항상 `requiresConfirmation: true` |
| `POST /agent/monitor {orderId}` | 서버가 주문 저장소에서 상태 요약을 만들고 `rule_actions`가 허용 행동을 정한다. 하나면 LLM 없이 반환, 여럿이면 LLM이 그 안에서만 고른다. 제안일 뿐 아무것도 실행하지 않는다 |
| `POST /agent/explain {orderId}` | 고정 한국어 템플릿을 만들고 LLM 재서술을 시도한다. 새 숫자, 필수 숫자 누락(필수 값 안의 숫자마다 전체 토큰이 일치해야 함: `1`은 `1000`으로 충족되지 않고, `4,196,700 HKD`나 `3 hours 20 minutes`는 그 안의 숫자로 확인), 한자/가나, 단위 `원`이 있으면 템플릿을 쓴다. 숫자 말은 템플릿 쪽으로 실패하는 규칙이다. 안전한 낱말(`만료`, `만기`, `이상`, `이하`, `이내`, `이후`, `이전`, `일부`, `일시`, `천천히`, `백업`)을 뺀 글에 `십 백 천 만 억 조`, 한자어 수사 연속(`삼천`, `이만`, `총삼천`, `오 개`), 고유어 수사(`하나 둘 셋 넷 다섯 여섯 일곱 여덟 아홉 열`, `한/두/세/네` + 단위), 영어 수사(`one`…`twenty`, `hundred`, `thousand`, `million`), `k`/`m`이 붙은 숫자가 있으면 그 낱말이 사실에 그대로 있을 때만 통과한다. 고정 템플릿은 사실에서 만들므로 항상 통과해야 하며 테스트가 확인한다. `guardPassed` 포함 |
| `POST /agent/decision {traceId, decision}` | 사용자의 결정(`applied`, `dismissed`)을 같은 trace에 `USER_DECISION`으로 기록 |
| `POST /agent/event {traceId, event}` | 결정이 아닌 화면 단계(`DRAFT_APPLIED`: 초안이 입력칸을 채움)를 같은 trace에 기록 |

`orderId`는 개인 주문 해시(`0x…` 64자리) 또는 기관 조건 주문의 세션 토큰이다.

## 추적

요청마다 trace id 하나로 `AI_PROPOSAL`(source, llmCalls, latencyMs, 토큰), `RULE_CHECK`(flagged, inferred, 허용 행동 또는 guard 결과), 이후 `DRAFT_APPLIED`(초안이 폼을 채웠을 때)와 `USER_DECISION`(실제 결정)을 `HSK_ORDER_LOG`에 남긴다. 문장 원문과 키는 남기지 않는다.

## 화면

- 개인 조건 주문 폼 아래 "문장으로 입력" 버튼. 한 줄 입력과 "초안 만들기"로 기존 입력칸을 채운다. 확인이 필요한 항목은 한 줄로 알린다. 검토와 서명은 기존 버튼으로 한다.
- 기존 `LocalOrder`의 "조건 추출" 결과 줄은 출처(규칙, Gemini, 로컬)를 보여 주고, `flagged`나 `inferred`가 있으면 "확인 필요: …" 한 줄을 더한다.
- 주문 카드마다 "AI 설명" 버튼. 진행 중이면 모니터 제안, 끝난 주문이면 설명 한 줄과 출처(Gemini, 로컬, 규칙).

## 비교 평가

```
make llm-eval
```

`scripts/llm/heldout.json`을 백엔드 모듈로 돌려 규칙만, 로컬만, Gemini만, 배포 파이프라인(mixed)을 비교하고 `reports/dual-market/llm-comparison.json`과 `.md`를 쓴다. 키가 없으면 Gemini 열, 로컬 서버가 없으면 로컬 열은 "not run". 호스팅 무료 티어의 속도 제한을 피하려면 `python scripts/llm/compare.py --pause 4`.

비교표에는 작업별로 "failed calls" 줄이 있다. 제공자별로 `오류 종류 HTTP상태 xN`을 센다(예: `gemini: HTTPStatusError 429 x12`, `gemini: EmptyContent 200 (length) x6`). 키와 응답 본문은 기록하지 않는다. 키를 넣은 한 번의 실행으로 Gemini 호출이 4xx(요청 형태 또는 속도 제한)인지, 200인데 본문이 빈 것(`length`: 토큰 한도에서 잘림)인지 구분할 수 있다.

키를 넣은 검토 실행(2026-12-01)에서 Gemini 실패는 전부 HTTP 429(무료 티어 속도 제한)였다: intent 12, monitor 8, explain 6. 요청 형태 문제가 아니므로 429 쿨다운(위)으로 처리하고 실패 기록은 그대로 둔다.
