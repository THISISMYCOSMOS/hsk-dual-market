# 로컬 거래 에이전트

거래 검토는 Ollama의 `qwen3:1.7b`로 등록된 최적화·검증 도구를 선택한다. 개인과 기관의 거래 엔진이 가격·수수료·잔량을 계산하고, 서명된 정책과 정산 계약이 집행 조건을 검사한다. 새 주문이나 시장 이벤트를 처리하는 작업자는 모델 응답을 기다리지 않는다.

## 주문 대화창

| 질문 | 표시되는 근거 |
|---|---|
| 왜 미체결이야? 매칭에 얼마나 걸려? | 마지막 평가 시각, 실제 검색 소요 시간, 주문 유효 시간, 확인된 대기·수수료·승인·잔액 사유 |
| 지갑 잔액 알려줘 | 개인은 해당 실행 환경의 토큰 잔액과 확인 가능한 정산 승인 한도, 기관은 인증된 계정의 모의 원장 잔액과 보유 lot |
| 목표 1,200 USDT까지 얼마나 더 필요해? | 개인은 현재 USDT 대비 차액. 기관 Account의 Funding 탭은 현재 잔액, 등록 주문으로 예상되는 매각 수량·현금, 기한 기준 부족액 |
| 주문 수량을 23으로 바꿔줘 | 조건 초안을 현재 입력과 비교. 선택하고 확인한 값을 양식에 반영 |

수치와 상태는 서버가 계산한다. 주문이 대기 중이면 조건에 맞는 주문을 기다리는 상태를 표시하며, 체결 예정 시간을 계산하지 않는다. 모니터링 제안은 팀원 브랜치의 규칙 우선 방식을 사용한다. 규칙이 다음 행동을 하나로 정하면 즉시 표시하고, 여러 안전한 제안이 가능할 때만 거래 모델이 목록 안에서 선택한다. [참고 커밋](https://github.com/THISISMYCOSMOS/hsk-dual-market/commit/c341bdd523a9a864b495795e336ee52ad71d8662)

명확한 대화 초안은 규칙으로 먼저 처리한다. 나머지 초안에는 `qwen2.5:3b`를 사용한다. 요청에 포함된 필드와 값만 허용하고, 애매한 경우에는 정확한 조건을 되묻는다. 모델 요청에는 이전 대화, 주문 조회 토큰, 서명, 지갑 조회 결과를 포함하지 않는다.

## 실행

Ollama를 설치한 뒤 첫 터미널에서 루프백 서버를 실행한다. [Ollama 설치](https://ollama.com/download/mac)

```sh
OLLAMA_NO_CLOUD=1 OLLAMA_MAX_LOADED_MODELS=1 ollama serve
```

두 번째 터미널의 저장소 루트에서 모델을 내려받고 앱을 실행한다.

```sh
ollama pull qwen3:1.7b
ollama pull qwen2.5:3b
LLM_PROVIDER=ollama make dev-fork
```

`HSK_TRADE_MODEL`, `HSK_CHAT_MODEL`로 모델을 바꿀 수 있다. `HSK_OLLAMA_URL` 기본값은 `http://127.0.0.1:11434`이며 루프백 주소를 받는다. 한 서버 프로세스에서 동시 추론 1개, 컨텍스트 2,048 토큰, 초안 출력 상한 120토큰을 사용한다. 개인 `/agent/review`는 기존 `HSK_RETAIL_AGENT_TOKEN_SHA256`으로 접근을 제어한다.

## 검증 명령

```sh
LLM_PROVIDER=ollama .runtime/venv/bin/python -m scripts.demo.llm_check
LLM_PROVIDER=ollama .runtime/venv/bin/python -m scripts.demo.hackathon.ai
.runtime/venv/bin/python -m scripts.demo.local_ai_bench --model-only qwen3:1.7b qwen2.5:3b
```

명령은 합성 주문을 사용한다. 기존 영상 재현은 `LLM_PROVIDER=llamacpp`를 명시한 로컬 호환 서버를 지원한다. [백엔드 실행 추적](AGENT-CLI.md)
