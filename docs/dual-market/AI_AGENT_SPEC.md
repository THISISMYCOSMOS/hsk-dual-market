# 통합 에이전트

개인 API와 기관 API는 같은 Chat Completions 도구 루프를 사용한다. 모델은 서버가 등록한 무인자 함수만 선택한다. 서버가 주문과 권한을 결합하고 비용·가격과 체결 가능 여부를 계산한다. 함수 결과 중 허용한 상태만 모델에 되돌려준다. 원본 기관 주문 및 사용자의 접근 토큰은 외부 모델 요청에 포함되지 않는다.

개인의 optimize_order는 후보를 계산하고 verify_fee_recovery는 공식 Python MCP SDK의 stdio 클라이언트로 별도 프로세스의 비용 회수 도구를 실행한다. validate_plan은 시뮬레이션 후 해시, 만료, 서명 지갑, 체인, 계약, 블록, 주문 잔량과 후보를 DB에 저장한다. 지갑이 해시에 서명하면 기존 서명 주문을 다시 검증해 로컬 Mock 또는 Fork에서만 실행한다. 기관의 검토는 소유권이 확인된 기관 프로세스 안에서만 수행한다. 별도 승인 경로에서 유효한 계획을 재검사한다.

LLM_PROVIDER=openai와 승인된 LLM_MODEL, OPENAI_API_KEY를 서버에 공급한다. 서버의 개인·기관 검토 및 주문 대화창은 OpenAI를 사용한다. 개인 검토 API의 모델 접근은 HSK_RETAIL_AGENT_TOKEN_SHA256으로 제어한다. AGENT_MAX_TOOL_CALLS, AGENT_MAX_EXECUTION_STEPS, AGENT_MAX_RUNTIME, LLM_TIMEOUT으로 호출량과 대기시간을 제한한다. 모델이 없을 때 검토 API는 호출 수 0과 MODEL_NOT_CONFIGURED를 반환한다. 기존 자연어 주문 초안은 로컬 파서가 처리한다.

개인·기관 주문 입력의 대화창은 명확한 조건을 규칙으로 읽고, 데모에서는 필요한 경우에만 OpenAI에 구조화된 초안을 요청한다. 충돌한 필드의 값을 선택한 뒤 확인하면 주문 입력칸에 반영된다. 상태 질문은 등록된 주문의 상태와 검토 기록으로 답변한다.

AI 검토는 요청 단위로 동작한다. 등록된 서명 주문의 상시 감시와 자동 재계산은 이벤트 작업자가 담당한다. 실제 모델의 속도, 선택 품질, 토큰 비용은 별도 실측이 필요하다.

실제 모델 검증 명령은 `.runtime/venv/bin/python -m scripts.demo.llm_check`이다. 임시 DB와 테스트 지갑으로 검토 도구를 호출한다. 모델 설정이 없으면 BLOCKED를 반환한다. 합성 주문을 사용하는 이 스크립트와 촬영 재현 명령은 `LLM_PROVIDER=ollama`를 명시한 로컬 모델도 실행할 수 있다. 서버의 도구 호출과 거래 엔진의 실행 흐름은 구조화 로그로 확인한다. [백엔드 실행 추적](AGENT-CLI.md)
