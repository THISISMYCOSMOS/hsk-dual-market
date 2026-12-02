# 백엔드 실행 추적 및 메인넷 운영

프로젝트 루트에서 `make setup`으로 Python·프론트엔드 의존성을 설치하고 `forge build --offline --root contracts`로 ABI와 바이트코드를 생성한다. 터미널에서는 Rich, 파일이나 파이프에서는 JSON Lines로 출력한다. 동일 주문의 이벤트는 `trace_id`로 연결한다. 시각은 UTC이며 `stage_ms`는 현재 추적 구간의 직전 이벤트 이후 경과 시간이다. 견적 호출에는 `quote_ms`도 기록한다. 저장된 로그에서 서명·기관 원문·암호화 키를 출력하지 않는다.

| 목적 | 실행 명령 | 실제로 수행하는 작업 |
|---|---|---|
| 과거 재생 | `make trace MODE=historical` | 보관한 블록 해시와 수량을 검산하여 당시 결과 표시 |
| 개인 고정 포크 | `make trace MODE=retail-fork` | 로컬 IPC Anvil에서 서명, HSKSwap 견적, 정산, 양측 잔액 대조 |
| 개인 최신 포크 | `make trace MODE=retail-latest` | 체인 177의 최신 블록 번호와 해시를 고정하고 같은 승인 조건의 주문 재검사 |
| 기관 로컬 | `make trace MODE=institution-local` | 합성 주문 암호화·서명 검증, 조합별 비용·RFQ 공개 범위 산출, 로컬 EVM 정산 |
| 기관 테스트넷 | `make trace MODE=institution-testnet` | 체인 133 및 테스트 지갑 잔액 조회 |
| 기관 테스트넷 제출 | `make trace MODE=institution-testnet ARGS=--submit-testnet` | 전용 테스트 지갑과 테스트 토큰 사용. 제출 저널로 중복 방지 |
| 거절 조건 검증 | `make trace MODE=security` | 수량 변경, 다른 서명자, 만료, 승인 상대 부족, 확정된 동일 정산 재제출, 비용 초과 시 실제 검증 결과 출력 |
| 메인넷 견적·팀 지갑 제출 | 아래 운영 명령 | 서명된 주문 파일과 검토한 배포가 필요 |
| 최신 포크 배포 | `make deploy-check` | 최신 블록에서 CREATE 가스 추정·실행 후 관리자 중단 호출 |

JSONL만 보관하려면 `make -s trace MODE=retail-fork ARGS=--json > retail.jsonl`을 사용한다. 거래 전후 토큰 잔액은 WHSK 18자리 및 USDT 6자리 원시 단위다. 예상 순절감액은 동일 블록 DEX 호가 기준이고, 영수증의 가스 사용량과 지갑 증감은 실제로 실행한 환경에서 측정한다. 후보가 없으면 체결 및 정산 비용을 기록하지 않는다. 팀 지갑 포크 준비 과정의 테스트 자산 공급·승인은 정산 거래 건수에서 제외된다.

### 로컬 주문 추적

프로젝트 루트에서 `tail -n 0 -f .runtime/auto-trade.jsonl`을 실행하면 주문의 유효성 검사, 상대 주문 조회, 비용 평가 및 결과를 순서대로 확인할 수 있다. `RESULT_READY`는 경로별 수량과 총순절감액을 기록한다. 실행 가능한 대체 경로가 없으면 `ORIGINAL_ROUTE_CALCULATED`와 `NO_FILL`을 기록한다. 트랜잭션 제출과 영수증은 같은 추적 ID로 연결한다.

| 동작 | 백엔드 코드 |
|---|---|
| 개인 주문 감시와 실행 단계 | [agent/worker.py](../../backend/app/agent/worker.py) |
| DEX·직접·혼합 경로 후보 탐색 | [optimizer/search.py](../../backend/app/optimizer/search.py) |
| 비용 상한, 수수료 및 최소 순이득 검사 | [economics/bounds.py](../../backend/app/economics/bounds.py), [economics/fees.py](../../backend/app/economics/fees.py) |
| 기관 주문 조합과 자금 목표 계산 | [institutional/book.py](../../backend/app/institutional/book.py) |
| 모델이 승인된 도구를 선택하는 과정 | [agent/orchestrator.py](../../backend/app/agent/orchestrator.py) |
| 구조화 거래 로그 | [trace.py](../../backend/app/trace.py) |

### 네트워크와 주소

서명 도메인과 RPC 체인 ID를 검사한다. 포크는 별도 Anvil IPC로 제한한다. 개인 CLI는 체인 177 서명 도메인을 포크 안에서 검증하고, 브라우저 포크는 체인 31337을 사용한다. 133 기관 정산은 자체 배포한 테스트 토큰과 InstitutionalSettlement ABI를 사용한다. 133에서 개인용 WHSK/USDT 풀은 검증하지 않아 비활성이다. 기관 어댑터는 공개 체인 177을 거부한다. Simulated TEE는 원격 증명을 제공하지 않으며 모든 기관 호가는 합성이다. [네트워크 주소 및 ABI](../../shared/networks/settlement.json)

WHSK와 USDT는 HashKey의 공식 토큰 목록을, Router와 Quoter는 HSKSwap SDK 1.0.3의 HASHKEY_MAINNET_ADDRESSES를 대조했다. 생성자는 체인 177에서 고정된 다섯 주소, Router/Quoter의 공통 Factory 및 그 Factory의 WHSK/USDT 3000 풀 주소를 검사한다. [HashKey 토큰](https://docs.hskchain.net/docs/Build-on-HashKey-Chain/Token-Contracts) · [HSKSwap SDK 배포 소스](https://registry.npmjs.org/@hskswap/sdk-core/-/sdk-core-1.0.3.tgz)

### 배포와 소스 검증

`.env.example`에 있는 항목을 셸 환경에 export한다. 배포용 주소와 운영자, 긴급 중단 관리자, 수수료 수령 지갑을 지정한다. DEPLOY_BUDGET_WEI 및 GAS_PRICE_CAP_WEI에 승인한 예산을 지정한다. 아래 첫 번째 명령은 시뮬레이션이다. 실제 배포는 별도 승인 후 두 번째 명령으로 수행한다.

```sh
cd contracts
forge script script/DeployQuoted.s.sol:DeployQuoted --rpc-url "$HSK_MAINNET_RPC" --sender "$DEPLOYER" --with-gas-price "$GAS_PRICE_CAP_WEI" --legacy
forge script script/DeployQuoted.s.sol:DeployQuoted --rpc-url "$HSK_MAINNET_RPC" --sender "$DEPLOYER" --with-gas-price "$GAS_PRICE_CAP_WEI" --legacy --account hsk-deployer --broadcast
```

승인 전 가스 가격·총비용·배포자의 HSK 잔액을 다시 대조한다. 블록 30,803,393의 포크 배포는 **2,624,901 gas**였다. 관측 가스 가격 500,001,000,000 wei 기준 실행비 1.312453124901 HSK, L1 데이터 비용 상한을 포함한 추정액은 **1.312717979393941847 HSK**였다. 블록 또는 데이터 가격이 변하면 금액도 변한다. [배포 영수증 측정값](../../reports/dual-market/latest-deployment-fork.json)

배포 영수증의 블록 번호·해시·계약 주소, 생성자 인수와 역할을 매니페스트에 기록한다. 검증기는 해당 블록의 바이트코드를 같은 컴파일 산출물 및 생성자 인수로 재구성한 런타임과 대조한다. 키 파일과 서명 파일은 저장소 밖에 둔다.

```sh
# contracts 디렉터리
../.runtime/venv/bin/python script/verify_deployment.py "$HSK_MAINNET_RPC" /private/deployment.json
forge verify-contract "$HSK_TEAM_SETTLEMENT" src/QuotedRetailSettlement.sol:QuotedRetailSettlement --show-standard-json-input > /tmp/hsk-standard-input.json
forge verify-contract "$HSK_TEAM_SETTLEMENT" src/QuotedRetailSettlement.sol:QuotedRetailSettlement --chain 177 --rpc-url "$HSK_MAINNET_RPC" --verifier blockscout --verifier-url https://hsk.blockscout.com/api/ --constructor-args "$ENCODED_CONSTRUCTOR_ARGS" --watch
```

매니페스트의 `contractName`은 `QuotedRetailSettlement`, `chainId`는 177이다. `addresses`에는 whsk, usdt, pool, router, quoter, settlement, admin, operator, feeRecipient를 넣는다. 검증 출력 해시를 HSK_TEAM_CODE_HASH에 사용한다. 생성자 인수는 Market 튜플(whsk, usdt, pool, router, quoter), admin, operator, feeRecipient 순서로 ABI 인코딩한다. 컴파일은 저장소의 solc 0.8.26, viaIR, Paris, optimizer 200 설정을 사용한다.

### 팀 지갑 거래 활성화와 중단

운영자는 검증한 계약·런타임 해시, 팀 지갑 목록, 1건당 WHSK 원시 수량 상한과 개별 비용 예산을 설정한다. 기본값에서 제출은 차단된다. 서명 파일에 승인된 개별 가격·수량·기한·순이득·가스 예산을 확인한다. 양측 정책 서명과 정산 서명이 모두 필요하다. 새 개인 거래 경로에는 합산 순절감 우선 규칙을 적용하고, 서비스 수수료 상한과 최소 순이득을 별도로 검사한다. 현 메인넷 실행기의 정산 수수료 승인액은 0이다.

```sh
# 프로젝트 루트
HSK_TRACE=1 .runtime/venv/bin/python -m backend.app.execution.authorized /private/team-order.json
# 승인된 팀 지갑 시험에서만 명시적으로 전송
HSK_TRACE=1 HSK_ENABLE_MAINNET_TRADING=true .runtime/venv/bin/python -m backend.app.execution.authorized /private/team-order.json --submit --keystore /private/operator.json
```

신규 제출 중단은 운영 환경에서 HSK_ENABLE_MAINNET_TRADING=false로 설정한다. 계약 수준 중단은 관리자 지갑에서 아래 호출을 승인하고 `paused()`를 확인한다. 이미 제출한 해시는 저널과 영수증으로 대조한다. 재개는 원인 검토 후 관리자가 false를 승인하고 파일럿 활성화를 별도로 승인한다.

```sh
cast send "$HSK_TEAM_SETTLEMENT" 'setPaused(bool)' true --account hsk-pause-admin --rpc-url "$HSK_MAINNET_RPC" --chain 177
cast call "$HSK_TEAM_SETTLEMENT" 'paused()(bool)' --rpc-url "$HSK_MAINNET_RPC"
```

관리자·운영자는 immutable이다. 팀 화이트리스트와 파일럿 금액 상한은 승인 실행기에서 강제한다. 계약은 주문 서명, 가격·수량·만료·누적 체결, 허용 토큰 및 운영자 권한을 검사한다. 운영자 키를 사용하는 다른 클라이언트에도 팀 전용 정책을 강제하려면 별도 온체인 제한이 필요하다.

### 검증 범위

고정 포크 거래는 실제 HSKSwap과 정산 계약에서 확인했다. 최신 포크 블록 30,803,439에서는 같은 지정가·최소이득 주문이 경제성 검사에서 제외되어 정산 제출이 없었다. 테스트넷 체인 ID 133은 조회됐고 팀 테스트 지갑 잔액은 0이었다. 기관 정산 영수증은 로컬 EVM에서 확인했다. 공개 테스트넷 영수증, 공개 메인넷 배포·소스 인증·팀 자금 실거래, 하드웨어 TEE 및 HTP 연결은 미검증이다. [실행별 구조화 로그](../../reports/dual-market/trace)
