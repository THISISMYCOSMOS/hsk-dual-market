# 메인넷 177 정산 리허설 (QuotedRetailSettlement)

2026-12-03 UTC. 모든 결과는 최신 메인넷 블록을 Anvil로 포크한 로컬 체인에서 얻었습니다. **실제 메인넷에는 읽기(블록·잔액 조회, eth_call, 포크)만 했고 tx는 하나도 보내지 않았습니다.**

스크립트: `scripts/demo/retail_mainnet.py`. 결과 JSON:

| 케이스 | 포크 블록 | 파일 |
|---|---|---|
| 1 WHSK, 운영자 손실 허용, Account 3 예산 측정 | 30983781 | `reports/dual-market/mainnet-settlement-rehearsal-20261203-1whsk.json` |
| 0.5 WHSK, 같은 조건, Account 3에 2.2 HSK만 | 30983795 | `reports/dual-market/mainnet-settlement-rehearsal-20261203-0.5whsk.json` |
| 100·1000 WHSK, 최소 크기 탐색, 실패 훈련 | 30983780 | `reports/dual-market/mainnet-settlement-rehearsal-20261203.json` |

## 요약

- **1 WHSK 직접 체결은 포크에서 성공했습니다.** 판매자는 +239, 구매자는 +239 micro-USDT로 둘 다 DEX 견적보다 엄격히 나았습니다(각 약 0.30%). 수수료는 0입니다. 운영자 가스 0.3188 HSK(0.0253 USDT)는 운영자가 부담합니다.
- 백엔드 `prepare`는 1 WHSK를 **운영자 경제성 때문에만** 거부합니다(`NO_BETTER_ROUTE`, 후보 사유 `FEE_CAP_OR_COST_LIMIT`). 그래서 `--accept-operator-loss` 옵트인을 추가했습니다. 자세한 내용은 아래 [운영자 손실 허용 플래그](#운영자-손실-허용-플래그---accept-operator-loss)에 있습니다.
- 새 지갑 세트로 1 WHSK를 하려면 **Account 3에 2.872 HSK가 먼저 필요하고, 실제로 사라지는 것은 0.587 HSK입니다.** 그 밖에 1.028 HSK가 0.0811 USDT로 바뀌어 Account 3에 돌아옵니다.
- **주의: 3.5 HSK에서 컨트랙트 배포 비용(약 1.293 HSK 소모, 배포 시 1.364 HSK 보유 필요)까지 낸다면 1 WHSK는 0.665 HSK 모자랍니다.** 이때는 0.5 WHSK로 하면 됩니다. 포크에서 2.2 HSK로 성공했고 Account 3에 1.858 HSK가 먼저 필요합니다. 배포 비용을 따로 낸다면 1 WHSK도 3.5 HSK 안에 들어갑니다.
- **실행 전 반드시 확인할 위험:** 177에서 백엔드는 견적 블록이 preflight 끝까지 head여야 합니다(블록 2초). 이 컨테이너의 RPC 왕복은 0.28초여서 `prepare` 한 번에 약 4.2초가 걸리고, 그러면 매번 `STALE_SNAPSHOT`이 납니다. Windows 컴퓨터에서는 `--check`가 지연을 재서 `staleSnapshotRisk`를 알려 줍니다. `HIGH`면 그 컴퓨터에서는 정산이 거의 불가능합니다. 자세한 내용은 [실패 대응](#실패했을-때-대응)에 있습니다.
- 운영자 손실 허용 없이 백엔드가 받아 주는 최소 크기는 **80 WHSK**입니다(75–79 거부, 1 WHSK 단위로 탐색).

## 1 WHSK 직접 체결: 실제 실행 절차 (로컬 Windows 세션용)

### 순서와 전제

1. **컨트랙트 배포는 이 절차에 포함되지 않습니다.** 별도 승인이 필요합니다. 배포 구성:
   - admin과 feeRecipient: `0x38708a4c3C109E02aBcae61c95e77415235a9027`
   - operator: `%USERPROFILE%\.hsk-operator\operator` 키 파일의 주소
   - 배포 후 두 값을 기록합니다: 컨트랙트 주소, 그리고 런타임 코드 해시(`cast keccak $(cast code <주소> --rpc-url https://mainnet.hsk.xyz)`). `--check`를 `--code-hash` 없이 실행하면 해시를 출력합니다.
2. 배포 비용:
   - 소모: 2,526,326 gas × 500 gwei = 1.2632 HSK, 여기에 L1 데이터 수수료 약 0.030 HSK를 더해 약 1.293 HSK
   - `DeployQuoted.s.sol` 예산 검사: 보유가 `(가스 + 100,000) × GAS_PRICE_CAP_WEI + L1 상한`을 넘어야 합니다. cap 501 gwei에서 1.364 HSK입니다.
3. 3.5 HSK 안에서의 판단:

| 배포비를 3.5 HSK에서 낼 때 | 배포 후 남는 HSK | 1 WHSK (먼저 2.872 필요) | 0.5 WHSK (먼저 1.858 필요) |
|---|---|---|---|
| 예 | 약 2.207 | **0.665 부족, 불가** | 가능 (여유 약 0.35) |
| 아니오 (배포는 다른 자금) | 3.5 | 가능 (여유 약 0.63) | 가능 |

0.5 WHSK로 바꿀 때는 아래 명령에서 `--size 1`만 `--size 0.5`로 바꿉니다.

### Windows 준비 (한 번)

```powershell
cd <저장소>                 # 브랜치 claude/practical-noether-alye5l
py -3.13 -m venv .venv      # Python 3.11 이상. 이 컨테이너는 3.13.18로 검증
.venv\Scripts\pip install web3==7.12.0 eth-account==0.14.0 pydantic==2.11.7
# contracts/out은 git에 없습니다. 둘 중 하나를 고릅니다:
#  (a) Foundry 설치 후:  cd contracts; forge build; cd ..
#  (b) 빌드한 컴퓨터에서 두 파일 복사:
#      contracts/out/QuotedRetailSettlement.sol/QuotedRetailSettlement.json
#      contracts/out/IHSKSwap.sol/IERC20.json
```

이 스크립트는 백엔드가 쓰는 POSIX 전용 `fcntl`을 Windows에서만 빈 모듈로 대체합니다. 백엔드의 잠금과 trace 파일 쓰기는 이 경로에서 쓰지 않습니다. 실제 실행에는 Anvil이 필요 없습니다.

### 명령 (PowerShell, 순서대로)

```powershell
$py = ".venv\Scripts\python.exe"
$K  = "$env:USERPROFILE\.hsk-operator"
$C  = "<배포된 QuotedRetailSettlement 주소>"
$H  = "<배포 기록의 런타임 코드 해시 0x...>"
$A3 = "<Account 3 주소>"

# 1) 일회용 판매자·구매자 지갑 (암호화 키 파일. 주소만 출력, 기존 파일은 덮어쓰지 않음)
& $py scripts\demo\retail_mainnet.py --new-keystore $K\seller.json --password-file $K\seller.pw
& $py scripts\demo\retail_mainnet.py --new-keystore $K\buyer.json  --password-file $K\buyer.pw

# 2) 읽기 전용 점검: 체인 177, 코드 해시, 빌드 일치, 마켓, admin/feeRecipient/operator, 가스, RPC 지연,
#    그리고 각 지갑에 보낼 HSK. 키 파일의 주소만 읽고 복호화하지 않음. 아무것도 보내지 않음
& $py scripts\demo\retail_mainnet.py --check --contract $C --code-hash $H `
    --size 1 --fee-cap 100 --gas-limit 900000 --budget-hsk 0.5 `
    --operator-keystore $K\operator --seller-keystore $K\seller.json --buyer-keystore $K\buyer.json `
    --out reports\dual-market\mainnet-check-1whsk.json
#    확인: problems가 [] 인지 (운영자 잔액 부족은 3단계 전이라 정상),
#          rpcLatency.staleSnapshotRisk가 LOW 인지,
#          wallets.operator/seller/buyer.needsHSK 와 totalToSendHSK

# 3) Account 3(지갑 앱)에서 needsHSK만큼 보냅니다. 포크 측정 기준 operator 0.4811, seller 1.1300, buyer 1.2276 HSK.
#    --check가 출력한 현재 값을 따릅니다.

# 4) 다시 --check (2와 같은 명령) → problems == [] 이어야 함

# 5) 실제 실행 (사용자 승인 후에만)
& $py scripts\demo\retail_mainnet.py --live --contract $C --code-hash $H `
    --size 1 --fee-cap 100 --gas-limit 900000 --budget-hsk 0.5 --accept-operator-loss `
    --operator-keystore $K\operator --operator-password-file $K\pw `
    --seller-keystore $K\seller.json --seller-password-file $K\seller.pw `
    --buyer-keystore $K\buyer.json --buyer-password-file $K\buyer.pw `
    --sweep-to $A3 --sweep-operator
```

`--live`가 보내는 tx:

| 순서 | 보내는 지갑 | tx |
|---|---|---|
| 1 | 판매자 | WHSK deposit (1 HSK) |
| 2 | 판매자 | WHSK approve |
| 3 | 구매자 | HSKSwap `exactInputSingle`, 네이티브 HSK로 USDT 구매 |
| 4 | 구매자 | USDT approve |
| 5 | 운영자 | `settleQuoted` |
| 6 | 판매자·구매자·운영자 | 회수: WHSK unwrap, USDT·HSK를 Account 3로 송금 (`--sweep-operator`를 빼면 운영자 HSK는 남김) |

- 결과 JSON은 `reports/dual-market/mainnet-settlement-live-<UTC시각>.json`에 tx마다 저장됩니다. 정산 tx 해시는 전송 직전에 기록됩니다.
- `--live`는 다음 중 하나라도 틀리면 tx를 보내기 전에 멈춥니다(`STOP ...`):
  - chain id 177
  - 코드 해시(`--code-hash`)
  - 런타임이 `contracts/out` 빌드와 같은지(immutable과 메타데이터 제외)
  - 마켓 주소 5개
  - admin·feeRecipient·operator
  - paused 여부
  - base fee 600 gwei 이하
  - 가스 예산: `gasLimit × cap + L1 상한 ≤ --budget-hsk`, 그리고 운영자 잔액
- 판매자·구매자·운영자는 서로 다른 지갑이어야 합니다. 크기는 `--max-size`(기본 2000)를 넘을 수 없습니다.
- 가스 가격 cap 기본값은 현재 가스 가격 + 0.2%(약 501 gwei)입니다. 백엔드는 정산을 legacy tx로 보내므로 **운영자는 base fee가 아니라 cap을 냅니다.** cap을 넉넉히 잡으면 그만큼 더 냅니다. 133 스크립트는 cap을 가스 가격의 2배로 잡았습니다.

## 리허설 결과

### 크기별 결과 표

| 크기 | 포크 블록 | 백엔드 `prepare` | 판매자 개선 (micro-USDT, %) | 구매자 개선 (micro-USDT, %) | 수수료 합계 (micro-USDT) | 운영자 gas used | 운영자 비용 @500 gwei + L1 (HSK / USDT) | 운영자 손익 (USDT) |
|---|---|---|---|---|---|---|---|---|
| 0.5 | 30983795 | 거부(운영자 경제성) → 플래그로 수락 | +120 (0.304%) | +120 (0.302%) | 0 | 633,569 | 0.3187 / 0.0253 | −0.0253 |
| **1** | 30983781 | 거부(운영자 경제성) → 플래그로 수락 | **+239 (0.303%)** | **+239 (0.301%)** | 0 | 633,723 | 0.3188 / 0.0253 | −0.0253 |
| 80 | 30983780 | 플래그 없이 수락하는 최소 크기 | (실행 안 함) | | | | | |
| 100 | 30983780 | 수락, DIRECT_MATCH | +8,259 (0.105%) | +8,260 (0.104%) | 31,373 | 674,458 | 0.3393 / 0.0270 | +0.0044 |
| 1000 | 30983780 | 수락, DIRECT_MATCH | +237,029 (0.300%) | +237,029 (0.298%) | 31,813 | 709,275 | 0.3568 / 0.0283 | +0.0035 |

- 개선액 정의:
  - 판매자: 받은 USDT(수수료 차감 후) − 컨트랙트가 정산 블록에서 다시 읽은 DEX 매도 견적
  - 구매자: DEX 매수 견적 − 낸 USDT(수수료 포함)
  - 값은 `OrderFilled` 이벤트의 `benchmarkUSDT`이고, 잔액 변화로 다시 확인했습니다.
- 운영자 비용: gas used × 500 gwei에 GasPriceOracle `getL1Fee`(약 0.002 HSK)를 더한 값입니다. `getOperatorFee`는 0입니다. USDT 환산은 같은 블록의 QuoterV2 exact-output 견적입니다.
- 실제 차감은 gas used × 501.001 gwei(cap)입니다. 예: 1 WHSK는 0.31750 HSK.
- 견적 차(1,000 WHSK): 매도 78.946971, 매수 79.453045 USDT, 차이 0.506 USDT(0.641%). 브리프의 0.64%와 같습니다.
- 100·1000의 gas used는 이전 포크(블록 30983509)보다 17k 많습니다(657k→674k, 692k→709k). 구매자가 네이티브 HSK로 USDT를 사서 정산 전 WHSK 잔액이 0이었기 때문입니다. 새 저장 슬롯을 쓰는 비용입니다.
- 최소 크기 탐색:
  - 결과: 50·75·78·79 거부, 80·81·87 수락.
  - 원인은 백엔드의 첫 가스 추정입니다. `prepare`는 측정 fixture(953,245 gas)로 수수료 하한 약 37,900 micro-USDT를 잡습니다. 실제 estimate는 75만–80만, gas used는 63만–71만이지만, 첫 패스에서 거부하면 실제 estimate로 다시 계산하지 않습니다.
  - 따라서 "80"은 백엔드가 받아 주는 최소 크기이고, 경제적 손익분기(약 65 WHSK)보다 큽니다.

### 1 WHSK: 새 지갑 세트의 전체 예산 (500 gwei, Account 3 3.5 HSK로 포크에서 측정)

판매자, 구매자, 운영자, Account 3을 모두 새 지갑으로 만들었습니다. Account 3만 3.5 HSK로 시작하고, 나머지는 실제 송금으로 받았습니다. 끝나고 모두 Account 3로 회수했습니다. Anvil은 L1 데이터 수수료를 걷지 않으므로 tx마다 오라클 `getL1Fee(raw tx)`로 계산해 더했습니다.

| # | tx | gas used | L2 수수료 (HSK) | L1 추정 (HSK) |
|---|---|---|---|---|
| 1 | Account 3 → 운영자 0.481126 HSK | 21,000 | 0.010500 | 0.000489 |
| 2 | Account 3 → 판매자 1.130000 HSK | 21,000 | 0.010500 | 0.000489 |
| 3 | Account 3 → 구매자 1.227550 HSK | 21,000 | 0.010500 | 0.000489 |
| 4 | 판매자 WHSK deposit (1 HSK) | 51,856 | 0.025928 | 0.000507 |
| 5 | 판매자 WHSK approve | 46,249 | 0.023125 | 0.000628 |
| 6 | 구매자 HSKSwap `exactInputSingle` (1.027550 HSK → 0.080334 USDT 이상, 네이티브 HSK) | 126,525 | 0.063263 | 0.000908 |
| 7 | 구매자 USDT approve | 46,195 | 0.023098 | 0.000610 |
| 8 | 운영자 `settleQuoted` | 633,723 | 0.317496 (cap 501 gwei로 실제 차감) | 0.001896 |
| 9 | 판매자 → Account 3 USDT 0.0792 | 46,672 | 0.023336 | 0.000610 |
| 10 | 판매자 → Account 3 남은 HSK | 21,000 | 0.010500 | 0.000485 |
| 11 | 구매자 WHSK unwrap (1 WHSK) | 37,432 | 0.018716 | 0.000522 |
| 12 | 구매자 → Account 3 USDT 0.001937 | 29,560 | 0.014780 | 0.000603 |
| 13 | 구매자 → Account 3 남은 HSK | 21,000 | 0.010500 | 0.000489 |
| 14 | 운영자 → Account 3 남은 HSK | 21,000 | 0.010500 | 0.000489 |

| 합계 | HSK |
|---|---|
| **먼저 필요한 HSK (Account 3 보유)**: 송금 3건 + 그 가스 | **2.8716** |
| 가스 (L2 0.5727 + L1 0.0092) | 0.5820 |
| 회수 후 지갑에 남는 잔돈 (L1 여유분) | 0.0052 |
| **실제로 사라지는 HSK** (가스 + 잔돈) | **0.5871** |
| USDT로 바뀐 HSK (구매자의 DEX 매수, 풀 수수료 0.3% 포함) → Account 3에 0.081137 USDT로 돌아옴 | 1.0275 |
| Account 3 HSK 감소 합계 | 1.6147 |

- 송금액은 tx마다 gas limit(추정 × 1.25 + 10k) × 가격을 낼 수 있게 잡았습니다:
  - 판매자 260k gas분
  - 구매자 400k gas분
  - 운영자 `gasLimit 900k × cap + L1 상한 + 회수 30k gas분`
  - 노드는 gas used가 아니라 gas limit × 가격만큼의 잔액을 요구합니다.
- 0.5 WHSK(Account 3 2.2 HSK로 시작):
  - 먼저 필요한 HSK 1.8582, 사라지는 HSK 0.5868
  - 0.5144 HSK가 0.040620 USDT로 돌아옴
  - 같은 14건, 운영자 gas used 633,569
- 돌려받은 USDT를 다시 HSK로 바꾸려면 스왑 1건(약 0.065 HSK 가스와 0.3%)이 더 듭니다. 이 비용은 위 표에 없습니다.

### 100·1000 WHSK 자금 (참고, 3.5 HSK로는 불가)

| | 100 WHSK | 1000 WHSK |
|---|---|---|
| 판매자 (일시적) | 100 HSK + 가스 0.13 | 1000 HSK + 가스 0.13 |
| 구매자 (일시적, DEX로 USDT 구매) | 103.27 HSK → 8.07 USDT, + 가스 0.2 | 1027.28 HSK → 80.30 USDT, + 가스 0.2 |
| 운영자 (보유) | gasLimit 1.2M × 501 gwei + L1 ≈ 0.61 | 같음 |
| 실제 소모 | 가스 약 0.6 HSK + DEX 매수 수수료 약 0.024 USDT | 가스 약 0.6 HSK + DEX 매수 수수료 약 0.24 USDT |

- 이 두 크기는 플래그 없이 수수료가 운영자 비용을 덮었습니다.
- 수수료 상한은 주문당 0.05 USDT, 가격 한도는 DEX 견적에서 1% 여유입니다.

## 운영자 손실 허용 플래그 (`--accept-operator-loss`)

**사용 여부: 1 WHSK와 0.5 WHSK 케이스에서 사용했습니다. 100·1000 WHSK에는 쓰지 않았습니다.**

**이유:** 1 WHSK의 DEX 매수·매도 견적 차는 478 micro-USDT입니다. 운영자 정산 비용은 약 29,700 micro-USDT입니다(estimate 744,924 gas × 500 gwei + L1). 백엔드는 이 비용을 수수료로 받아야 하므로 `NO_BETTER_ROUTE`로 거부합니다. DIRECT_MATCH 후보의 사유는 `FEE_CAP_OR_COST_LIMIT`이었습니다(feeLower 37,898 > 서명된 수수료 상한 합 200). 이것은 운영자 쪽 경제성입니다. 사용자 쪽 조건은 모두 충족됐습니다. 133 거래와 같이 운영자가 손실을 부담하고 그 사실을 공개합니다.

**동작:**
- 스크립트는 항상 먼저 백엔드를 그대로 호출합니다.
- 다음 두 조건이 모두 맞을 때만 다시 호출합니다:
  - 거부가 `NO_BETTER_ROUTE`이고, DEX_ONLY가 아닌 모든 후보의 사유가 운영자 경제성(`INSUFFICIENT_SAVING`, `FEE_CAP_OR_COST_LIMIT`)뿐일 때
  - 플래그가 주어졌을 때
- 두 번째 호출에서는 `authorized.prepare` 안에서 만들어지는 `MarketSnapshot`의 `paid_direct_cost`(운영자 비용)와 `minimum_operator_profit`만 0으로 둡니다. 런타임 래핑이고, 백엔드 코드는 고치지 않았습니다.
- 결과적으로 수수료는 0이고, 운영자는 가스를 냅니다.
- 첫 거부 사유와 청구하지 않은 운영자 비용은 JSON의 `prepare.refusedWithoutOperatorLossFlag`, `operatorLossAccepted.operatorCostNotChargedMicroUSDT`에 남습니다.

**그대로 유지되는 것:**
- 각자 서명한 가격 한도(판매자 최소 0.078171, 구매자 최대 0.080234 USDT)
- `minImprovementAmount` 1 micro-USDT
- 수수료 상한(주문당 100 micro-USDT)
- 백엔드 검사: 서명 검증, 가스 예산과 가스 가격 cap, preflight `eth_call`과 `estimateGas`, 견적 블록 = head
- 컨트랙트 검사: `settleQuoted`의 `QuoteChanged`, `PriceLimit`, `Uneconomic`, `FeeLimit`

포크에서 두 사람 모두 DEX 기준보다 엄격히 나았습니다(`bothStrictlyBetterThanDex: true`). 판매자는 79,200을 받았고 기준은 78,961입니다. 구매자는 79,200을 냈고 기준은 79,439입니다.

## 실패했을 때 대응

포크 실패 훈련은 1000 WHSK, 블록 30983780에서 했습니다.

| 상황 | 포크에서 본 결과 | 손실 | 대응 |
|---|---|---|---|
| **`QuoteChanged`**: 계획 후 다른 사람이 풀에서 거래 | 다른 지갑이 1 WHSK를 판 뒤 운영자가 보낸 `settleQuoted`가 `QuoteChanged`로 되돌려짐 | 운영자 가스만: 138,320 gas, 0.0713 HSK(0.0057 USDT, L1 포함). 토큰은 움직이지 않고 주문은 소진되지 않음 | 같은 `--live` 명령을 다시 실행합니다. 준비 단계는 잔액·승인을 확인하고 없는 것만 보냅니다. 새 nonce로 다시 서명해서 다시 계산합니다. 반복되면 풀이 바쁜 시간대를 피합니다 |
| **잔액 부족**: 구매자 USDT가 필요량의 절반 | `prepare`의 preflight `eth_call`이 `TransferMismatch()`로 거부, tx 없음 | 없음 | `--check`로 `wallets.buyer.needsUSDT`/`needsHSK`를 보고 채운 뒤 다시 실행합니다. `--live`는 USDT가 모자라면 기본적으로 HSKSwap에서 삽니다(`--buyer-funding swap`). HSK가 모자라면 스왑이나 approve 단계에서 tx가 실패하거나 노드가 거부합니다 |
| **승인 누락**: 구매자가 정산 컨트랙트를 approve하지 않음 | 위와 같이 `TransferMismatch()`로 거부, tx 없음 | 없음 | `--live`를 다시 실행하면 approve부터 합니다(정확한 금액만, 기존 값이 0이 아니고 모자라면 먼저 0으로) |
| `STALE_SNAPSHOT` | 견적 블록이 preflight 끝에 head가 아님 | 없음 | 새 블록 직후에 자동으로 다시 시도합니다(`--prepare-attempts`, 기본 20). 20번 다 실패하면 RPC가 너무 느린 것입니다. `--check`의 `rpcLatency`를 봅니다. 더 가까운 RPC(`--rpc`)를 쓰거나 다른 네트워크에서 실행합니다. 177 지연 허용은 백엔드 수정이 필요하므로 하지 않았습니다 |
| `NO_BETTER_ROUTE` | 경제성 거부 | 없음 | 1 WHSK·0.5 WHSK는 `--accept-operator-loss` 필요. 사용자 쪽 이유(가격 한도·최소 개선)로 거부되면 플래그가 있어도 진행하지 않습니다(`operatorLossFlag: not applied`) |
| `STOP ...` (코드 해시·운영자·역할·예산·base fee) | tx 보내기 전 정지 | 없음 | 메시지대로 값을 고칩니다. 코드 해시는 배포 기록과 `--check` 출력이 같아야 합니다 |
| 실행 중 끊김 | JSON에 tx마다 기록, 정산 tx 해시는 전송 전에 기록 | 상황별 | **다시 실행하기 전에** 마지막 JSON의 `settlementTx`를 탐색기(https://hsk.blockscout.com)에서 확인합니다. 이미 성공했다면 다시 실행하지 않습니다. 다시 실행하면 판매자가 다시 deposit하고 두 번째 거래를 합니다. 회수만 남았다면 지갑 앱이나 같은 키로 수동 송금합니다 |

## 확인하지 못한 점

- Windows에서 직접 실행하지는 못했습니다. 경로는 `pathlib`만 쓰고 POSIX 전용 호출이 없습니다. `fcntl`을 막은 상태에서 스크립트를 import하고 `--help`를 실행해 봤습니다.
- `--live` 경로는 2초 블록 로컬 포크에서 끝까지 검증했습니다:
  - 메모리 키 사용
  - 운영자 자금 전달, 스왑, 서명, `prepare` 재시도, 정산, 회수
  - 잘못된 코드 해시, 잘못된 운영자 키, 작은 예산은 모두 멈춤
  - 실제 메인넷 RPC 지연에서의 성공 여부는 확인하지 못했습니다.
- 이 컨테이너에서 측정한 값(`scripts/demo/retail_mainnet.py`의 `rpc_latency`와 같은 방식):
  - 메인넷 RPC 왕복 중앙값 0.28초
  - prepare와 비슷한 읽기 순서 1회 7.1–8.4초(블록 3–4개)
  - 여기서 `--live`를 하면 `STALE_SNAPSHOT`으로 끝났을 것입니다. Windows 쪽 값은 `--check`로 확인해야 합니다.
- L1 데이터 수수료는 Anvil이 걷지 않으므로 오라클로 계산했습니다(tx당 0.0005–0.002 HSK).
- 메인넷 배포는 `DeployQuoted.s.sol`이 아니라 같은 빌드 산출물로 Python에서 했습니다(Anvil 계정 0). 배포 예산 수치는 측정 가스와 오라클로 계산했습니다.
- 운영자 키 파일은 v3 JSON 키스토어라고 가정했습니다(`cast wallet import`나 eth-account 형식). `--check`는 파일의 `address` 필드를 읽고, 필드가 없으면 `--operator <주소>`를 줍니다.
- 포크 시점 이후 가격이나 가스 가격이 바뀌면 크기별 개선액과 최소 크기가 바뀝니다.
