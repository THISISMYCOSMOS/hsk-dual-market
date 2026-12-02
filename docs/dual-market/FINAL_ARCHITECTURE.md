# HSK Dual-Market 구조

| 구성 | 입력 | 처리와 출력 |
|---|---|---|
| 개인 거래 화면 및 FastAPI | 서명 주문, 같은 블록의 HSKSwap 견적 | 매수·매도, 직접·혼합 및 기준 DEX 비교, 지갑별 절감액과 체결 결과 |
| 통합 화면의 기관 거래 및 전용 FastAPI | 인증된 기관, 서명 주문, 초기 원장 잔고 | 암호화된 주문장, 승인 상대 조합, 목표 달성 여부와 해당 기관의 체결분 |
| 공통 AI 모듈 | 서버가 정한 검토 목적과 허용된 도구 | 도구 호출·재호출, 구조화된 검토 결과, 검증된 계획에 대한 승인 요청 |
| 공통 경제 계산 | 정수 수량, 가격·비용·수수료 제한, 최소 이득 | 가능한 체결 가격과 비용 회수에 필요한 최소 수수료 |
| 정산과 검증 | 승인된 계획과 지갑 서명 | 개인은 Solidity 및 HSKSwap, 기관은 모의 원장 또는 별도 승인 자산 EVM 인도 경로 |

개인 상태는 SQLAlchemy 주문장과 이벤트 작업자가 관리한다. 기관 전용 서비스는 독립 프로세스와 SQLite 저장소, 별도 키·권한 구성을 사용한다. AI 모델은 원본 기관 주문에 접근할 수 없고 실제 수량과 가격은 결정론적 엔진이 산출한다. 거래가 체인에 들어가면 최종 체결 calldata와 토큰 이동은 공개될 수 있다.

소스 진입점은 frontend/src/DualMarket.tsx, backend/app/api/main.py, backend/app/institutional/service.py, backend/app/agent/orchestrator.py다. contracts/src와 contracts/script에는 정산과 배포 코드가 있다.
