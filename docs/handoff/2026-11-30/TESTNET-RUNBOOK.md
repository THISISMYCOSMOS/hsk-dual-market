# HSK 테스트넷 실행 가이드 (2026-11-30 로컬 세션 → 다음 작업자)

기관 경로는 공개 테스트넷(체인 133)에서 정산을 마쳤습니다. 개인 경로는 지갑 4개를 만들어 두었고, faucet 입금을 기다리는 중입니다.
이 문서의 명령은 모두 WSL Ubuntu에서 실행합니다. 공개 테스트넷에 보내는 명령(⚠ 표시)은 팀의 명시적 승인 후에만 실행합니다.

## 1. 현재 상태

| 항목 | 상태 | 근거 |
|---|---|---|
| 기관 정산 (C-1 기관 서명, B-2 재사용 배포) | 테스트넷 완료 | 정산 tx `0xb67ca2699f27cdd75376c04f10427541e5b715f94a9b83074e25531121dca1ac`, status 1, 블록 36,431,008, 가스 178,152 |
| 기관 정산 계약 | 배포됨 | `0xa38805EF6a8B43123DE7b1F9DC6aD7A99FC9EF4b` |
| 기관 코드 버전 | 로컬 커밋 `72fc440` | 브랜치 `claude/institutional-fixes` (푸시 안 함) |
| 개인 경로 코드 | 검토 통과, 커밋 전 | 브랜치 `claude/retail-fixes` |
| 개인 경로 테스트넷 | faucet 대기 | 지갑 4개 생성 완료 (아래 3절) |

## 2. 환경

```sh
. ~/.hsk-env.sh                 # node 22, forge v1.5.1, uv를 PATH에 추가 (.bashrc는 건드리지 않음)
hsk-heavy <명령>                 # 무거운 작업(테스트, anvil, 전송)을 한 번에 하나만 실행하는 잠금
```

| 경로 | 용도 |
|---|---|
| `~/hsk` | 기준 체크아웃 (`claude/sleepy-lamport-ijwxpq`, dff0680) |
| `~/hsk-wt/institutional` | 기관 작업 공간 (`72fc440`) |
| `~/hsk-wt/retail` | 개인 작업 공간 |
| `~/hsk-tools/` | 작업 목록 `TASKS.md`, 검사 도구 `gate.py`, 기록 `testnet/`, `rehearsal/` |

## 3. 지갑

faucet: **https://faucet.hskchain.net/faucet** (`https://faucet.hsk.xyz/`가 이 주소로 넘어갑니다)

| 역할 | 주소 | 보관 | 필요한 HSK (기본 설정) |
|---|---|---|---|
| 기관 운영 지갑 | `0x92f3B20586E7ceF734c1D0faD769FC495599fc92` | `~/hsk-wt/institutional/.runtime/institution-testnet/` | 잔액 약 0.098 (추가 실행 1회 약 0.0005) |
| 개인 deployer | `0xD15092afaEdC224c4EE2ADA548bA595702a65309` | keystore `hsk-retail-deployer` | 풀 유동성 20 + 가스 약 0.02 |
| 개인 operator | `0x1B0911f05562a9089C37EAd8d6316E98CC73E50f` | keystore `hsk-retail-operator` | 약 0.01 |
| 개인 seller | `0xBFFdb7C17Bd81E1E7A106262b4e5801010d0ed51` | keystore `hsk-retail-seller` | 약 1.01 (WHSK 1개 매도분 포함) |
| 개인 buyer | `0xbC6ac7659bB9dDB979DceC73B0743da4C5a463A3` | keystore `hsk-retail-buyer` | 약 0.01 |

- 개인 지갑 keystore는 `~/.foundry/keystores/`, 비밀번호 파일은 `~/hsk-tools/wallets/<keystore 이름>.password`(권한 600)에 있습니다. 개인 키와 비밀번호는 출력하거나 저장소에 넣지 않습니다.
- 모두 테스트넷 전용 지갑입니다. 메인넷 자산을 넣지 않습니다.
- deployer의 20 HSK는 풀 깊이일 뿐이라 faucet 양에 맞춰 줄일 수 있습니다(5절 `LIQUIDITY_WHSK`).

잔액 확인:
```sh
for a in 0xD15092afaEdC224c4EE2ADA548bA595702a65309 0x1B0911f05562a9089C37EAd8d6316E98CC73E50f \
         0xBFFdb7C17Bd81E1E7A106262b4e5801010d0ed51 0xbC6ac7659bB9dDB979DceC73B0743da4C5a463A3; do
  echo "$a $(cast balance $a --rpc-url https://testnet.hsk.xyz --ether)"; done
```

## 4. 기관 경로

```sh
cd ~/hsk-wt/institutional
make trace MODE=institution-testnet                                    # 점검만: 잔액 확인 후 PREVIEW_ONLY
hsk-heavy make trace MODE=institution-testnet ARGS=--submit-testnet    # ⚠ 첫 실행: 배포 1회 + 정산 (이미 완료)
hsk-heavy make trace MODE=institution-testnet ARGS="--submit-testnet --new-run"   # ⚠ 추가 정산: 같은 계약 재사용
```
- `--new-run` 없이 다시 실행하면 새로 보내지 않고 지난 결과를 다시 보고합니다.
- 전송 중 중단되면 같은 명령을 다시 실행합니다. 체인을 다시 조회해서, 같은 서명 거래만 다시 보내고 두 번째 배포는 하지 않습니다.
- 결과 로그: `~/hsk-tools/testnet/institution-testnet-*.jsonl`

결과 직접 확인:
```sh
cast receipt 0xb67ca2699f27cdd75376c04f10427541e5b715f94a9b83074e25531121dca1ac --rpc-url https://testnet.hsk.xyz
cast code 0xa38805EF6a8B43123DE7b1F9DC6aD7A99FC9EF4b --rpc-url https://testnet.hsk.xyz | wc -c
```

## 5. 개인 경로 (순서대로)

상세 형식은 `~/hsk-wt/retail/docs/dual-market/TESTNET-RETAIL.md`에 있습니다. 아래는 이번에 만든 지갑 이름을 넣은 순서입니다.

1. 개인 브랜치 커밋 (팀 승인 후, 푸시 안 함).
2. 포크 검증: `cd ~/hsk-wt/retail && hsk-heavy make test-testnet-retail-fork` (공개 전송 없음).
3. ⚠ 테스트 USDT와 WHSK/tUSDT 0.3% 풀:
   ```sh
   cd ~/hsk-wt/retail/contracts
   P=~/hsk-tools/wallets
   DEPLOYER=0xD15092afaEdC224c4EE2ADA548bA595702a65309 USDT_MICRO_PER_WHSK=80713 LIQUIDITY_WHSK=20000000000000000000 \
   MINT_TO=0xbC6ac7659bB9dDB979DceC73B0743da4C5a463A3 MINT_USDT_MICRO=1000000 \
   forge script script/DeployTestnetMarket.s.sol:DeployTestnetMarket --rpc-url https://testnet.hsk.xyz \
     --broadcast --slow --account hsk-retail-deployer --password-file $P/hsk-retail-deployer.password
   ```
   출력의 `usdt`, `pool`을 기록합니다.
4. ⚠ 정산 계약(QuotedRetailSettlement, 133 분기):
   ```sh
   TESTNET_USDT=<usdt> TESTNET_POOL=<pool> DEPLOYER=0xD15092afaEdC224c4EE2ADA548bA595702a65309 \
   PAUSE_ADMIN=0xD15092afaEdC224c4EE2ADA548bA595702a65309 SETTLEMENT_OPERATOR=0x1B0911f05562a9089C37EAd8d6316E98CC73E50f \
   FEE_RECIPIENT=0xD15092afaEdC224c4EE2ADA548bA595702a65309 DEPLOY_BUDGET_WEI=50000000000000000 GAS_PRICE_CAP_WEI=3000000000 \
   forge script script/DeployQuoted.s.sol:DeployQuoted --rpc-url https://testnet.hsk.xyz \
     --broadcast --slow --account hsk-retail-deployer --password-file $P/hsk-retail-deployer.password
   ```
5. ⚠ 최초 승인: seller는 HSK 1개를 WHSK로 바꾸고 정산 계약에 승인, buyer는 tUSDT를 승인합니다 (`TESTNET-RETAIL.md` 3절, `--account hsk-retail-seller` / `hsk-retail-buyer`와 각 `--password-file`).
6. 승인 파일 `auth.json`(저장소 밖) 작성, 두 지갑 서명, 미리보기에서 `Route Found`(HYBRID_MATCH) 확인 (`TESTNET-RETAIL.md` 4~5절). 이득 배분이 3%를 넘으면 `BENEFIT_SPLIT_DEVIATION`으로 거부되는 것이 정상입니다.
7. ⚠ 정산 제출 (`TESTNET-RETAIL.md` 6절, operator keystore `~/.foundry/keystores/hsk-retail-operator`). 다시 실행하면 새로 보내지 않고 기존 영수증을 조회합니다.

## 6. 지킬 것

- ⚠ 공개 테스트넷 전송, 커밋, 푸시, 병합은 팀 승인 후에만 합니다.
- Gemini API 키는 사용자가 직접 `~/.hsk-llm-key`에 넣습니다. 저장소, 로그, 문서에 쓰지 않습니다. 대화에 노출된 키는 교체합니다.
- 테스트넷 정산 성공을 HTP 연동 성공이나 실제 기관 거래로 표현하지 않습니다(기획안 6절). 기관 상대 B~E는 목업 키입니다.
- 남은 작업과 상태는 `~/hsk-tools/TASKS.md`가 기준입니다.
