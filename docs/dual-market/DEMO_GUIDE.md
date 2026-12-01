# 로컬 시연

먼저 저장소 루트에서 `make setup`을 실행하고 Foundry, solc 0.8.26, Chrome을 준비한다. 아래의 Fork 시나리오는 공개 RPC에서 상태를 읽어 로컬 Anvil에만 트랜잭션을 제출한다.

## 한 주소에서 개인·기관 거래 시연

1. 저장소 루트에서 `make demo-all`을 실행하고 준비 메시지가 뜰 때까지 터미널을 열어 둔다. [통합 거래 화면](http://127.0.0.1:5189/)을 연다.
2. **Retail**에서 매수·매도 방향과 WHSK 수량을 선택해 기준 견적과 예상 수취액 또는 지불액을 비교한다. Fork 모드에서 서명과 정산은 로컬 체인 31337에서 처리된다.
3. **Institutional → Private order desk → Import session file**에서 실행 터미널에 표시된 `demo-session.json`을 선택한다. macOS 파일 선택 창에서 ⌘⇧G로 경로를 붙여 넣을 수 있다. 그러면 서명된 매도 주문과 잔량이 열린다.
4. **Funding**에서 미래 시각을 선택한다. **Target cash balance (USDT)**에 `8000`을 입력하고 **Calculate funding plan**을 눌러 승인된 매수기관 두 곳과 100,000 WHSK를 체결하는 계획을 확인한다. 정산 전에 목표를 `10000`으로 높이면 부족액을 볼 수 있다. **Review goal with AI**는 모델을 설정한 환경에서 실행된다.
5. **Orders → Preview settlement**에서 체결 수량, 순수취액, 비용, 수수료 및 서명 가격 대비 개선액을 확인한다. 승인하려면 30초 안에 **Confirm simulated settlement**를 누른다. **Fill receipt**와 갱신된 잔량을 확인한다. 기관 원장은 **Simulated ledger**로 표시된다.
6. 기관의 로컬 EVM 인도는 **Institutional → Venue execution → Quote / settlement → Details**에서 **Final settlement → Local EVM**을 선택한다. **One-shot execution code**에 시작 터미널의 코드를 입력하고 창을 닫아 실행한다. 예시로 **Trading asset → USD**, **Settlement currency → HKD**, 수량 **10000**을 선택하고 **Auto Trade**를 누른다. 체결 후 로컬 트랜잭션 해시와 토큰 잔액 대조 결과를 확인할 수 있다. 이 시연은 세션당 매수·매도를 각 한 번 실행한다. **Retail**을 누르면 같은 주소에서 개인 거래로 돌아간다.

시연 주문은 시작 후 한 시간 동안 유효하다. 터미널에서 Ctrl+C로 종료하면 임시 원장과 세션 파일이 정리된다.

| 장면 | 명령 | 보여줄 결과 |
|---|---|---|
| 개인 혼합 체결 | `make test-authorized-fork` | 1,000 WHSK 중 600 직접·400 HSKSwap, 두 참여자의 과금 후 이득과 영수증 |
| 비용이 높은 거래와 반대 주문 부재 | `make demo-local` | costly/empty에서 기준 견적만 표시되고 실제 체결 수량이 0 |
| 기관 비공개 매칭·인도 | `make test-institution-ui` | 양방향 지갑 서명과 Local EVM 잔액 대조 |
| 기관의 현금 확보 목표 | `make demo-private-goal` | 사전에 등록된 두 상대 주문으로 목표 달성, 높은 목표에는 부족액 반환 |
| AI 및 계획 보호 | `.runtime/venv/bin/python -m pytest -q backend/tests/test_agent_review.py` | 실제 stdio MCP와 서명 승인. 모델 응답은 테스트 대역 |

[기관 콘솔](INSTITUTIONAL_DEPLOYMENT.md) · [AI 구성](AI_AGENT_SPEC.md) · [검증 결과](../../reports/final_validation.md)
