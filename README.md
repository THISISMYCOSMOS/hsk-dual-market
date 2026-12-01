# HSK Dual-Market

HashKey Chain의 개인 WHSK/USDT 주문과 기관 비공개 주문을 처리하는 거래 경로 비교 데모입니다. 개인은 직접 매칭·HSKSwap 잔량 처리의 비용을 비교하고, 기관은 승인된 기관·시장조성자의 등록 호가에서 전량을 채울 조합을 찾습니다.

## 로컬에서 실행

Python 3.12, Node 22, npm 환경에서 실행합니다.

```sh
make setup
make dev
```

기본 주소는 http://127.0.0.1:5173 입니다. 기본 백엔드는 SQLite와 모의 잔액을 사용합니다. 개인 화면의 Quote preview와 실제 서명을 저장하는 Conditional order는 별도 흐름입니다. 기관 주문장과 호가는 세션별 합성 데이터이며 현재 암호화 방식은 libsodium sealed box입니다. 로컬 모델을 설정하지 않은 기본 실행의 자연어 입력은 규칙 기반입니다.

## 검증과 기록

- `make demo-local`은 현재 개인 엔진의 직접·혼합·미체결 사례를 계산합니다.
- `make test`는 프론트 빌드, 브라우저, 현재 Solidity 및 백엔드 테스트를 실행합니다. Foundry, solc 0.8.26과 Chrome 또는 Playwright Chromium이 필요합니다.
- `make test-fork`는 HSK RPC에서 과거 상태를 읽어 로컬 체인에서 정산과 잔액을 검증합니다. `make institution-local`은 로컬 EVM에서 기관 인도를 검증합니다.
- `make backtest`는 보관된 ZIP의 당시 정책을 재생합니다. Historical Replay 및 분석 화면의 블록·영수증은 과거 기록입니다. 새 재생 결과는 `.runtime/reports/`에 기록합니다.
- Docker 구성은 PostgreSQL을 사용합니다. 기관 조건 주문을 저장할 때는 지속적으로 사용할 32바이트 키를 `HSK_PRIVATE_PREORDER_KEY`에 64자리 hex로 공급합니다. 설정 항목은 [.env.example](.env.example)에 있습니다.

[최종 요구사항](docs/dual-market/FINAL_REQUIREMENTS.md) · [저장소 감사](reports/repository_audit.md) · [정리 내역](reports/cleanup_log.md) · [파일별 분류](reports/file_inventory.csv) · [다음 단계](reports/implementation_gap.md)

기존 [실행 기록](docs/dual-market/EXECUTION.md)과 [당시 CLI 안내](docs/dual-market/AGENT-CLI.md)는 PART 0 이전 환경의 검증 자료입니다. 그 안의 수수료율, RFQ, fallback, 배포 예시 및 성능 수치는 당시 버전에 해당합니다.
