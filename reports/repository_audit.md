# HSK Dual-Market 저장소 감사

2026-12-02 · 기준 커밋 `9750d03` · PART 0 정리 후 평가

이 저장소는 개인 주문의 비용을 비교하는 엔진, 기관 합성 호가를 처리하는 비공개 데모, 두 흐름을 검증하는 계약·포크·브라우저 도구로 구성된다. 개인 직접·혼합 체결과 기관 테스트 토큰 인도는 이번 감사에서 실행했다. 양 시장이 공유하는 최적화 목적함수와 실제 모델 기반 통합 에이전트는 후속 작업이다.

## 범위와 실행 구조

Git 기준 파일 211개를 대상으로 소스, 마이그레이션, 패키지, 환경 예시, 계약·ABI, 압축 원본 목록, 데이터·보고서 및 미디어를 조사했다. Git 내부 객체, 설치 패키지와 빌드 캐시는 집계에서 제외했다. ZIP은 파일별로 1건으로 세었으며 내부 경로·무결성과 기존 재생 테스트를 확인했다. 파일별 역할, 분류 및 연결은 [목록](file_inventory.csv)에 있다.

| 경로 | 실제 진입점과 흐름 |
|---|---|
| 기본 웹 | `make dev → scripts/integration/dev.py`가 Vite와 Uvicorn을 실행한다. `frontend/src/main.tsx`가 기본 `DualMarket` 또는 해시로 선택한 주문장·이력·분석 화면을 연다. Vite/Nginx가 `/engine` 요청을 FastAPI로 전달한다. |
| 개인 견적 | `DualMarket → POST /retail/preview → price_order → compare`. 합성 주문장으로 실제 후보를 계산한다. `POST /retail/live`는 체인 177의 읽기 전용 DEX 견적이다. Historical Replay는 명시적으로 선택한 당시 영수증을 읽고 Archived result를 반환한다. |
| 개인 조건 주문 | `LocalOrder → engine.ts → POST /orders → Store.register → Worker.step/evaluate → collect → compare → check/settle`. 승인·잔액·기한·순절감액을 확인하고 모의 체결을 원장에 기록한다. 포크 모드는 별도 정산 서명, Anvil, 영수증 대사를 사용한다. 메인넷 팀 지갑 CLI는 웹 서버와 다른 진입점이다. |
| 기관 거래 | `privateOrder.ts → /institutional/sessions → 서명·sealed box → /institutional/route 또는 /preorders`. 서버가 해시·서명·권한을 확인하고 등록된 합성 호가에서 전량 조합을 탐색한다. 조건 주문은 암호화해 저장한 뒤 호가 변동·기한을 재평가한다. |
| 기관 정산 | 전용 릴레이에서 `DemoRelay → HSKTestnetAdapter → InstitutionalSettlement`로 선택된 최종 체결을 전달한다. 별도 승인 코드와 테스트 토큰을 사용한다. 로컬 USD/HKD 매수·매도에서 영수증과 참가자별 잔액 대사를 확인했다. |
| AI 관련 | 기본 입력 폼은 브라우저 또는 서버의 규칙 기반 파서다. 별도 `AgentQuery → /agent/ask → route_tools`는 설정 시 로컬 Ollama에 도구 목록을 전달한다. 서버가 호출 가능한 도구와 인자를 정하고 결과를 반환한다. 일반 사용자의 질문에서 실행 도구는 허용하지 않는다. |
| 재현 및 자료 | `backtest/`는 체인 수집·포크 대사 코드, `backtests/`는 이전 실험 ZIP이다. `data/`는 관측 데이터와 서명 벡터, `shared/`는 타입·ABI·네트워크 계약, `config/`는 체인·계약 조사 설정이다. `reports/`와 기존 `docs/`의 측정값·화면·영상은 역사적 근거다. |

**기술 스택**은 React 19, TypeScript, Vite, viem, libsodium, Python 3.12, FastAPI/Pydantic, SQLAlchemy/Alembic, SQLite 또는 PostgreSQL, PyNaCl, web3.py/eth-account, Solidity 0.8.26, Foundry/Anvil이다. pytest와 Playwright가 서버 및 실제 브라우저 진입점을 시험한다. Docker Compose는 정적 프론트, API, PostgreSQL 및 별도 Anvil 서비스를 정의한다.

## 확정 요구사항 대비 상태

| 시장·기능 | 상태 | 이번 검증과 남은 범위 |
|---|---|---|
| 개인 WHSK/USDT·등록 반대 주문·직접/혼합/부분·개별 가격 및 순절감 하한 | IMPLEMENTED_AND_TESTED | pytest, 브라우저 서명 주문, Solidity, 고정 블록 포크 대사. 합성 기본 1,000 매도에서 600 직접 + 400 DEX. 비용 과다 및 빈 책에서는 전송 없이 기준가만 산출했다. |
| 즉시 탐색·제출 전 확인 | IMPLEMENTED_AND_TESTED | 등록 후 워커 기동, 견적 조기 수집 종료, 서명·가격·수량·가스·블록 확인을 로컬에서 실행했다. 1.5초 견적 수집 상한과 주문 유효기한은 남아 있다. |
| 동적 수수료·실질 비용·운영자 수익 | PARTIALLY_IMPLEMENTED | 양자 가격 탐색은 사용자별 비용/수수료 한도와 지출 근거를 사용한다. 다자 수수료, 실시간 전체 비용 및 통화 환산, 운영자 손익까지 포함한 공동 최적화는 미완성이다. 일반 읽기 공급자는 비용 상한을 모르면 후보를 차단한다. |
| 개인 공개 메인넷 제출 | IMPLEMENTED_NOT_VERIFIED | 별도 권한 제한 CLI의 포크 경로는 검증했다. 배포 매니페스트의 실제 정산 주소·영수증은 비어 있고 공개망 자금 전송은 검증 범위 밖이다. |
| 기관 등록 호가·상대 조합 | MOCK_ONLY | 실제 조합 탐색과 허용 상대 확인은 동작한다. 호가·거래 관계·비용은 세션별로 생성한 합성 입력이다. 실제 기관이 계속 유지하는 공유 비공개 주문장은 없다. |
| 기관 서명·해시·암호문·예약 복구 | IMPLEMENTED_AND_TESTED | API와 브라우저를 통해 암호문을 접수했고, 서명·범위·만료·중복·재시작 회귀를 실행했다. 구버전 저장 주문은 원래 서명을 검증해 기존 등록 호가로만 평가한다. |
| AES-256-GCM | INCORRECT_IMPLEMENTATION | 전송은 libsodium sealed box, 예약 DB는 PyNaCl SecretBox를 쓴다. 현재 암호화와 새 요구의 알고리즘·키 체계가 다르다. |
| 기관 전용 실행 환경·RBAC·테넌트별 접근 | PARTIALLY_IMPLEMENTED | Bearer 세션·상대 허용 목록·1회 승인 코드가 있다. 기관 신원 및 역할 기반 접근제어와 독립 서비스/DB는 NOT_IMPLEMENTED다. 개인·기관 라우터가 같은 앱·저장소를 공유한다. |
| 기관 가격·수량·수수료·금융 목적·정산 제약 | PARTIALLY_IMPLEMENTED | 매수/매도별 한도가격, 비용, 분할 수량, 전량 충족 여부를 검사한다. 상대가 제시한 고정가격과 모의 비용을 사용하며 기관별 목적·결제 제약과 동적 수수료는 후속 대상이다. |
| 선택 상대 인도·Settlement Adapter | PARTIALLY_IMPLEMENTED | 로컬 테스트 토큰의 서명·잔액 대사는 IMPLEMENTED_AND_TESTED. 실제 기관 API 및 운영기관별 최소 정보 전달 인터페이스는 MOCK_ONLY 또는 미구현이다. 공개 테스트넷 인도는 BLOCKED. |
| 하드웨어 TEE·원격 증명 | FUTURE_EXTENSION | 현재 실행 환경은 소프트웨어 프로세스다. 원격 증명을 요구하면 세션 요청을 거절한다. |
| 실제 LLM API·Function Calling | PARTIALLY_IMPLEMENTED | 선택적 `LocalPlanner`는 실제 HTTP 요청을 만들고 tool_calls를 파싱한다. 기본 실행은 모델 호출 0회다. 주입한 플래너 테스트는 통과했다. 실제 모델 응답 검증은 로컬 Ollama 서비스 부재로 BLOCKED다. |
| 양 시장 공통 에이전트·재계획·공통 최적화 | NOT_IMPLEMENTED | 개인 이벤트 워커와 기관 호가 탐색은 별도다. 도구 결과를 모델에 재입력해 재계획하는 루프나 양 시장 승인 범위를 아우르는 집행자는 없다. |
| 기관 원문의 외부 모델 송신 차단 | PARTIALLY_IMPLEMENTED | 기관 라우터는 모델을 호출하지 않고, 암호문 경로에 외부 호출이 없는지 시험한다. 향후 통합 모델에 적용할 허용 필드·출력 검사·별도 권한은 없다. |
| 공식 가산점 기술 연동 | BLOCKED | 최종 공식 대회·시즌·규정과 증빙 대상 기술이 특정되지 않았다. 과거 패턴 문서만으로 가산점이나 연동 완료를 판정할 수 없다. |

## 중복과 주요 문제

- 계약의 EIP-712 정산 주문과 백엔드의 정책 주문은 서로 다른 도메인·집행 권한을 서명한다. 두 모델과 양쪽 서명 벡터를 유지했다. 같은 계약 벡터를 같은 JS 라이브러리로 검사하던 별도 CLI만 제거했다.
- `optimizer/search.py`는 제한된 주문 수·조합·수량에서 탐색한다. `quote_engine/window.py`는 같은 탐색기를 사용해 필요한 견적을 수집한다. 기관 `routing.py`는 정수 lot, 별도 통화, 허용 상대의 전량 충족 조합을 평가한다. 공통 평가 규격을 마련하기 전 두 엔진을 병합하면 이 제약을 잃는다.
- 양자 직접 체결의 수수료는 두 참여자의 비용회수액·승인 여유 중 최솟값이다. 사용자 절감 합계를 먼저 최대화하면 서비스 수수료가 0인 가격이 선택될 수 있다. `operator_summary`의 순이익은 미산출이다. 최소 손익 기준과 비용 통화 환산은 PART 1의 선행 결정이다.
- 프론트와 서버의 자연어 파서, 바운드가 다른 여러 견적 경로, 기관의 세션별 호가와 지속 주문 저장소는 부분적으로 역할이 겹친다. 각 진입점과 서명·가격 조건을 보존하면서 후속 PART에서 통합해야 한다.
- 기관 모의 시세는 정해진 가격 변동을 재생한다. LP 유동성 변경 시험은 견적 갱신 검증이다. 운영 경로에서 LP 자동관리, 미래가격 예측, 확률 기반 주문 매칭 또는 RFQ 응답 확률 계산은 발견되지 않았다.
- `READ_ONLY`, `MOCK`, `FORK`의 증거 수준이 다르다. 저장소 원본의 공개 체인 관측·포크 영수증·합성 원장·UI 재생은 각각 표시한다. 포크 가스비와 예측 순절감액은 공개 체인의 실현 손익으로 집계하지 않는다.

[파일별 분류](file_inventory.csv) · [전후 검증과 삭제 목록](cleanup_log.md) · [우선순위별 후속 작업](implementation_gap.md)
