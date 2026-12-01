# 개인 경로 HSK 테스트넷(133) 실행 절차

이 절차는 사용자가 직접 실행합니다. 저장소 코드는 공개 테스트넷에 아무것도 전송하지 않았습니다.
같은 스크립트와 실행기를 로컬 테스트넷 포크에서 끝까지 검증했습니다.

```sh
make test-testnet-retail-fork   # 포크 검증 재실행. 결과: reports/dual-market/retail-testnet-fork.json
```

## 준비

- 지갑 4개: `deployer`(풀 유동성과 배포 가스), `operator`(정산 가스), `seller`(WHSK로 바꿀 HSK), `buyer`(테스트 USDT를 받음)
- 각 지갑은 faucet(https://faucet.hsk.xyz/)에서 HSK를 받습니다. 아래 기본값 기준 필요량은 다음과 같습니다.
  - deployer: `LIQUIDITY_WHSK` + 약 0.02 HSK
  - seller: 1 HSK + 약 0.001 HSK
  - operator, buyer: 각 약 0.005 HSK
- faucet 수량이 적으면 `LIQUIDITY_WHSK`와 주문 수량을 같은 비율로 줄입니다.
- 키는 foundry keystore(`cast wallet import <name> --interactive`)에 둡니다. 아래 `--account <name>`이 그 이름입니다.

```sh
export RPC=https://testnet.hsk.xyz
forge build --offline --root contracts
```

## 1. 테스트 USDT와 WHSK/tUSDT 0.3% 풀

```sh
cd contracts
DEPLOYER=<deployer 주소> USDT_MICRO_PER_WHSK=80713 LIQUIDITY_WHSK=20000000000000000000 \
MINT_TO=<buyer 주소> MINT_USDT_MICRO=1000000 \
forge script script/DeployTestnetMarket.s.sol:DeployTestnetMarket \
  --rpc-url $RPC --broadcast --slow --account deployer
cd ..
```

출력의 `== Return ==`에서 `usdt`, `pool`을 기록합니다. 스크립트는 다음을 수행합니다.
- tUSDT(6 decimals)를 배포합니다.
- 테스트넷 Factory `0x2dC2…3A0`에서 WHSK/tUSDT 3000 풀을 생성하고 0.080713 USDT/WHSK로 초기화합니다.
- HSK를 WHSK로 바꿔 full-range 유동성을 넣습니다.

## 2. QuotedRetailSettlement 배포 (133 분기)

```sh
cd contracts
TESTNET_USDT=<usdt> TESTNET_POOL=<pool> DEPLOYER=<deployer> PAUSE_ADMIN=<deployer> \
SETTLEMENT_OPERATOR=<operator 주소> FEE_RECIPIENT=<deployer> \
DEPLOY_BUDGET_WEI=50000000000000000 GAS_PRICE_CAP_WEI=3000000000 \
forge script script/DeployQuoted.s.sol:DeployQuoted --rpc-url $RPC --broadcast --slow --account deployer
cd ..
export SETTLEMENT=<출력의 deployed>
export CODE_HASH=$(cast keccak $(cast code $SETTLEMENT --rpc-url $RPC))
```

생성자는 router·quoter·WHSK가 테스트넷 HSKSwap 값인지, `factory.getPool(WHSK, USDT, 3000) == pool`인지 검사합니다.

## 3. 최초 승인 (각 지갑이 직접 전송)

```sh
cast send 0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6 "deposit()" --value 1ether --rpc-url $RPC --account seller
cast send 0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6 "approve(address,uint256)" $SETTLEMENT 1000000000000000000 --rpc-url $RPC --account seller
cast send <usdt> "approve(address,uint256)" $SETTLEMENT 60000 --rpc-url $RPC --account buyer
```

두 `approve`의 트랜잭션 해시가 각 참가자의 `approvalReceipt`가 됩니다. 실행기는 이 영수증의 가스, L2·L1 비용을 그 사용자의 승인비로 반영합니다.

## 4. 승인 파일(저장소 밖)

`auth.json`의 형식은 `backend/app/execution/authorized.py`의 `Authorization`과 같습니다. 값은 다음과 같이 넣습니다.

- 공통: `chainId: 133`, `contract: $SETTLEMENT`, `codeHash: $CODE_HASH`, `operator`, `approvedWallets: [seller, buyer]`
- 한도: `maxWHSKRaw: "1000000000000000000"`, `gasLimit: 1500000`, `gasPriceCapWei: 3000000000`, `operatorBudgetWei: 10000000000000000`, `expires`(unix초)
- seller 주문: WHSK→tUSDT, `EXACT_IN`, `fixedAmount 1e18`, `limitAmount 70000`, `IMMEDIATE`, `allowDex true`, `minSaving 1`, `maxCost 50000`, `reusedAllowance false`, `approvalReceipt`
- buyer 주문: tUSDT→WHSK, `EXACT_OUT`, `fixedAmount 6e17`, `limitAmount 60000`, `LIMIT`, `allowDex false`, 나머지는 seller와 같음
- 두 주문 모두 `nonce "1"`, `expiry`, `allowPartial false`, `allowFallback false`, `priority SAVINGS`

로컬 포크 검증에서 실행기에 넣은 승인 파일과 같은 형식입니다(`backend/tests/testnet_retail_fork.py`).

## 5. 서명과 미리보기

```sh
export HSK_TESTNET_RPC=$RPC HSK_TESTNET_USDT=<usdt> HSK_TESTNET_POOL=<pool>
.runtime/venv/bin/python -m backend.app.execution.authorized auth.json --messages > messages.json
jq '.[0][0]' messages.json > seller-policy.json;  jq '.[0][1]' messages.json > seller-settlement.json
jq '.[1][0]' messages.json > buyer-policy.json;   jq '.[1][1]' messages.json > buyer-settlement.json
cast wallet sign --data --from-file seller-policy.json --account seller      # → policySignature
cast wallet sign --data --from-file seller-settlement.json --account seller  # → settlementSignature
cast wallet sign --data --from-file buyer-policy.json --account buyer
cast wallet sign --data --from-file buyer-settlement.json --account buyer
# 서명을 auth.json 각 participant에 넣은 뒤 (전송 없음):
.runtime/venv/bin/python -m backend.app.execution.authorized auth.json
```

`"status": "Route Found"`와 선택 경로(`HYBRID_MATCH`)를 확인합니다. 선택 경로가 없으면 `NO_BETTER_ROUTE`가 나옵니다. 한쪽의 비용 차감 후 순이득이 0 이하이거나 서명한 최소 순이득에 못 미치면 그 후보는 제외됩니다. 이득 배분이 고르지 않다는 이유로는 제외되지 않습니다. 3% 배분 규칙(`BENEFIT_SPLIT_DEVIATION`)은 2026-12-01 사용자 결정으로 제거되었으며, 이후 측정에서 필요하다고 확인될 때만 다시 도입할 수 있습니다.

`HSK_TESTNET_USDT`, `HSK_TESTNET_POOL`은 1단계 출력의 값이며, 실행기는 계약의 `usdt()`·`pool()`이 이 값과 같은지 확인합니다(`shared/networks/settlement.json`에 주소를 기록하면 파일 값이 우선). 값이 없으면 `MARKET_UNCONFIGURED`, 다르면 `MARKET_MISMATCH`입니다. 계약의 operator와 코드 해시가 승인 파일과 일치한 뒤에만 이 쌍이 주문에 사용됩니다.

## 6. 전송 (명시적 승인 후)

```sh
HSK_ENABLE_TESTNET_TRADING=true HSK_TEAM_SETTLEMENT=$SETTLEMENT HSK_TEAM_CODE_HASH=$CODE_HASH \
HSK_TEAM_WALLETS=<seller>,<buyer> HSK_TEAM_MAX_WHSK_RAW=1000000000000000000 \
.runtime/venv/bin/python -m backend.app.execution.authorized auth.json --submit --keystore <operator keystore 파일>
```

- 전송 전에 `.runtime/testnet-submissions/<주문해시>.json`에 해시를 기록합니다.
- 같은 명령을 다시 실행하면 새로 전송하지 않고 기존 영수증을 조회합니다.
- 출력에는 영수증, 체결 이벤트, 두 지갑의 블록 전후 잔액이 나옵니다.
