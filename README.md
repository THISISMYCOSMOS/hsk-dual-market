# HSK Dual-Market

HSK Chain 개인 주문의 거래비용과 기관 주문의 신규 정보 공개를 줄이는 주문 라우팅 데모입니다.

## 주문 처리

- Retail Quote preview는 직접 매칭, HSKSwap, 혼합 경로를 비교합니다. 기본 합성 주문장에서 1,000 WHSK 매도 중 600을 직접 매칭하고 400을 DEX로 보내는 견적을 제공합니다.
- Retail Conditional order는 서명한 양쪽 주문의 가격, 수량, 기한, 최대 비용과 최소 순이득을 검사합니다. 비용 차감 후 총순절감액을 최대화하고 동률이면 양측 이득 차이가 작은 후보를 택합니다. 사용자가 허용한 부분 체결과 잔량 대기를 지원합니다.
- Institutional은 암호화된 서명 주문과 허용된 기관·시장조성자 견적을 비교합니다. 기존 견적으로 채우기 어려운 잔량만 승인 범위 안에서 RFQ를 요청합니다. 조건 주문 기한은 시간 단위입니다.

React/Vite에서 입력한 주문을 Python/FastAPI가 검증하고 SQLite에 상태를 보관합니다. 로컬 화면은 모의 체결이며 기관 호가는 합성 데이터입니다. 실제 HTP 연동과 TEE 원격 증명은 미구현입니다. Solidity 계약 정산은 별도의 로컬 EVM 및 포크에서 검증합니다.

## 실행

Python 3.12, Node.js 22, npm을 사용합니다. 계약 테스트에는 Foundry와 solc 0.8.26, 브라우저 테스트에는 Chrome 또는 Playwright Chromium이 필요합니다.

```sh
make setup
make dev
```

http://127.0.0.1:5173 에서 데모를 엽니다. 다른 터미널에서 주문 로그를 확인합니다.

```sh
tail -n 0 -f .runtime/auto-trade.readable.log
```

## 환경변수와 테스트

기본 데모는 키 없이 실행됩니다. 선택 설정은 셸에 export합니다. 포트는 HSK_WEB_PORT와 HSK_API_PORT, 포크 RPC는 HSK_FORK_RPC, 테스트넷 RPC는 HSK_TESTNET_RPC입니다. 테스트넷 체인 ID는 133, 메인넷은 177입니다. HSK_ENABLE_MAINNET_TRADING은 기본 false입니다. [환경변수 예시](.env.example)

```sh
make test
make trace MODE=historical
make trace MODE=security
make trace MODE=institution-local
```

외부 RPC를 사용하는 개인 정산 재현은 `make trace MODE=retail-fork`, 테스트넷 연결 확인은 `make trace MODE=institution-testnet`입니다. [운영 안내](docs/dual-market/AGENT-CLI.md) · [검증 로그](reports/dual-market/trace)

## 설계 검토

[사용자 흐름 비교와 검증 시나리오](docs/dual-market/hackathon-user-flow-patterns.md) · [백엔드와 에이전트 구현 기준](docs/dual-market/hackathon-backend-agent-patterns.md)
