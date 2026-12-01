# 로컬 시연

먼저 저장소 루트에서 `make setup`을 실행하고 Foundry, solc 0.8.26, Chrome을 준비한다. 아래의 Fork 시나리오는 공개 RPC에서 상태를 읽어 로컬 Anvil에만 트랜잭션을 제출한다.

**통합 시연 명령은 `make demo-all`이다.** 임시 Fork, 정산 계약, 개인 API·웹과 기관 전용 DB·콘솔이 기동한다. 기관 테스트 주문 3개가 등록되며 터미널에는 이번 시연의 접근 토큰과 주문 ID가 담긴 소유자 전용 파일의 경로가 표시된다. 기관 콘솔에서 토큰과 주문 ID를 입력해 체결 예상, 목표 계산, 모의 정산을 차례로 확인한다. 기본 포트는 개인 웹 5189, 개인 API 8767, 지갑 RPC 8754, 기관 8770이다. Ctrl+C로 종료하면 임시 데이터와 로그인 파일이 정리된다.

| 장면 | 명령 | 보여줄 결과 |
|---|---|---|
| 개인 혼합 체결 | `make test-authorized-fork` | 1,000 WHSK 중 600 직접·400 HSKSwap, 두 참여자의 과금 후 이득과 영수증 |
| 비용이 높은 거래와 반대 주문 부재 | `make demo-local` | costly/empty에서 기준 견적만 표시되고 실제 체결 수량이 0 |
| 기관 비공개 매칭·인도 | `make test-institution-ui` | 양방향 지갑 서명과 Local EVM 잔액 대조 |
| 기관의 현금 확보 목표 | `make demo-private-goal` | 사전에 등록된 두 상대 주문으로 목표 달성, 높은 목표에는 부족액 반환 |
| AI 및 계획 보호 | `.runtime/venv/bin/python -m pytest -q backend/tests/test_agent_review.py` | 실제 stdio MCP와 서명 승인. 모델 응답은 테스트 대역 |

개인 지갑 화면은 `make dev-fork`를 실행해 출력된 로컬 URL에서 연다. 전용 기관 콘솔은 기관 배포 안내의 별도 주소에서 토큰과 등록된 지갑으로 접속한다. 기관 금융 목적의 개선액은 서명 가격 대비 개선액이다. 로컬 모델 또는 승인된 API 설정이 있을 때 개인 주문 ID 입력 후 모델 검토를 선택한다. 실제 모델 실행 영상을 촬영하려면 호출 수·사용 토큰·응답과 실제 도구 결과를 그 세션에서 확인해야 한다.

[기관 콘솔](INSTITUTIONAL_DEPLOYMENT.md) · [AI 구성](AI_AGENT_SPEC.md) · [검증 결과](../../reports/final_validation.md)
