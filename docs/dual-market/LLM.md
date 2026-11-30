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

- 호출마다 기본 서버(4초), 로컬 서버(10초), 규칙 결과 순서. 재시도 없음. 응답의 `source`는 `gemini`, `local`, `rule`.
- 동시 요청 1개(세마포어). 4개가 대기 중이면 바로 규칙 결과와 `busy: true`.
- LRU 캐시 256개, 키는 (작업, 정규화한 입력). 캐시가 맞으면 호출하지 않는다.
- 기관 호출은 `sensitive=True`로 표시하며 기본 서버로 나가지 않는다. 상태 코드와 개수만 보낸다.
- `max_tokens`: intent 120, monitor 20, explain 160. intent와 monitor는 JSON schema 출력.

## 엔드포인트

| 엔드포인트 | 하는 일 |
|---|---|
| `POST /agent/intent {text}` | 규칙 파서가 side, 수량, 가격과 방향을 모두 읽고 한글 수사, 상대 수량, 규칙이 못 읽는 조건 표현이 없으면 LLM 없이 `llmCalls: 0`으로 반환. 아니면 LLM 초안을 검증하고 규칙 결과와 대조해 `flagged`, `inferred`를 채운다. 항상 `requiresConfirmation: true` |
| `POST /agent/monitor {orderId}` | 서버가 주문 저장소에서 상태 요약을 만들고 `rule_actions`가 허용 행동을 정한다. 하나면 LLM 없이 반환, 여럿이면 LLM이 그 안에서만 고른다. 제안일 뿐 아무것도 실행하지 않는다 |
| `POST /agent/explain {orderId}` | 고정 한국어 템플릿을 만들고 LLM 재서술을 시도한다. 새 숫자, 필수 숫자 누락, 한자/가나, 단위 `원`이 있으면 템플릿을 쓴다. `guardPassed` 포함 |
| `POST /agent/decision {traceId, decision}` | 사용자의 결정(`applied`, `dismissed`)을 같은 trace에 기록 |

`orderId`는 개인 주문 해시(`0x…` 64자리) 또는 기관 조건 주문의 세션 토큰이다.

## 추적

요청마다 trace id 하나로 `AI_PROPOSAL`(source, llmCalls, latencyMs, 토큰), `RULE_CHECK`(flagged, inferred, 허용 행동 또는 guard 결과), 이후 `USER_DECISION`을 `HSK_ORDER_LOG`에 남긴다. 문장 원문과 키는 남기지 않는다.

## 화면

- 개인 조건 주문 폼 아래 "문장으로 입력" 버튼. 한 줄 입력과 "초안 만들기"로 기존 입력칸을 채운다. 확인이 필요한 항목은 한 줄로 알린다. 검토와 서명은 기존 버튼으로 한다.
- 주문 카드마다 "AI 설명" 버튼. 진행 중이면 모니터 제안, 끝난 주문이면 설명 한 줄과 출처(Gemini, 로컬, 규칙).

## 비교 평가

```
make llm-eval
```

`scripts/llm/heldout.json`을 백엔드 모듈로 돌려 규칙만, 로컬만, Gemini만, 배포 파이프라인(mixed)을 비교하고 `reports/dual-market/llm-comparison.json`과 `.md`를 쓴다. 키가 없으면 Gemini 열, 로컬 서버가 없으면 로컬 열은 "not run". 호스팅 무료 티어의 속도 제한을 피하려면 `python scripts/llm/compare.py --pause 4`.
