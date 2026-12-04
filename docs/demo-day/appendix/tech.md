# 부록: 기술 구현

2026-12-04 작성. 브랜치 `claude/practical-noether-alye5l`, 커밋 `2a258c3` 기준 줄 번호입니다. 코드에서 확인한 것만 적었습니다. `faq-v2.md` A절에 이미 있는 질문은 다시 쓰지 않고 "faq-v2 A4 참고"처럼 가리킵니다. 표현 규칙은 `pitch-prep.md`의 '쓰면 안 되는 표현'(PP:291-310)과 faq-v2의 추가 표(F2:462-475)를 따릅니다.

출처 줄임말:

| 줄임말 | 파일 |
| --- | --- |
| SOL | `contracts/src/Settlement.sol` |
| QRS | `contracts/src/QuotedRetailSettlement.sol` |
| MKT | `contracts/src/Market.sol` |
| OV | `contracts/src/OrderValidation.sol` |
| ISS | `contracts/src/InstitutionalSettlement.sol` |
| IF | `contracts/interfaces/IHSKSwap.sol` |
| AUTH | `backend/app/execution/authorized.py` |
| EXE | `backend/app/execution/settlement.py` |
| SRCH | `backend/app/optimizer/search.py` |
| COP | `backend/app/agent/copilot.py` |
| ORC | `backend/app/agent/orchestrator.py` |
| MAIN | `backend/app/api/main.py` |
| RM | `README.md` |
| TR | `docs/demo-day/test-run-20261204.md` |
| PP | `docs/demo-day/pitch-prep.md` |
| F2 | `docs/demo-day/faq-v2.md` |

---

## 1. 구조 한눈에

### 구성 요소

| 구성 | 하는 일 | 근거 |
| --- | --- | --- |
| 컨트랙트 | 리테일은 `QuotedRetailSettlement`(= `Settlement` + 견적 고정 함수 하나). 기관은 `InstitutionalSettlement`. Solidity 0.8.26, `via_ir`, 프록시 없음 | QRS:9-31, SOL:10, ISS:14, `contracts/foundry.toml:1-8` |
| 엔진 (Python, FastAPI) | 주문장, 한 블록에 고정한 견적 수집, 경로 탐색, 수수료 배분, 실행 계획 생성, eth_call 사전 실행, 영수증 대조 | SRCH:47-221, `backend/app/quote_engine/window.py:16-59`, EXE:80-194, AUTH:175-329 |
| 로컬 모델 | Ollama를 같은 컴퓨터에서만 부릅니다. 코파일럿과 계획 검토는 `qwen3:1.7b`, 주문 대화 초안은 `qwen2.5:3b` | ORC:25-26, ORC:147-168, MAIN:615, `backend/app/agent/order_chat.py:471` |
| 프런트엔드 | React + viem. 첫 화면은 리테일/기관 전환 화면(`DualMarket`), `#탭` 주소로 작업 화면 6개(Trade, Orderbook, Agent Activity, Execution History, Analytics & Verification, Order Entry) | `frontend/src/main.tsx:11-18`, `frontend/src/main.tsx:218-236`, `docs/details/screens.md:5-7` |
| 운영 스크립트 | 133과 메인넷의 정산 tx를 보내는 쪽. 브라우저는 정산 tx를 보내지 않습니다 | `scripts/demo/retail_testnet.py:164-173`, `scripts/demo/retail_mainnet.py:587`, `scripts/demo/institution.py:167-175`, RM:128 |
| 실행 환경 | `docker-compose.yml`: nginx + 백엔드(MOCK) + Postgres 16 + Anvil. `compose.readonly.yml`: 메인넷 읽기 전용, 읽기 전용 파일시스템, 권한 제거. `compose.institution.yml`: 기관 서비스를 별도 네트워크와 secrets로 분리 | `docker-compose.yml:16-50`, `compose.readonly.yml:9-15`, `compose.institution.yml:4-18`, `compose.institution.yml:28-32` |

업그레이드·관리자 권한은 faq-v2 A9 참고.

### 주문 하나가 서명에서 정산까지 가는 길 (리테일, 133·메인넷 경로)

```mermaid
flowchart LR
  W[지갑 또는 스크립트 키<br/>EIP-712 서명 2개] --> S[운영 스크립트]
  S --> P[엔진 prepare<br/>견적 고정, 탐색, 계획, eth_call]
  P -->|QuoterV2 읽기| Q[(HSKSwap 풀)]
  S -->|settleQuoted tx| C[QuotedRetailSettlement]
  C -->|견적 다시 계산| Q
  C -->|남은 물량 스왑| R[SwapRouter02]
  S --> V[영수증 대조]
```

1. **주문 필드를 정산 주문으로 옮깁니다.** 엔진 주문을 컨트랙트 `Order` 18개 필드로 바꿉니다. 받는 주소는 주문자 자신, 지정 실행자는 운영자입니다. (EXE:39-61, AUTH:90-96, OV:6-25)
2. **사용자가 두 메시지에 서명합니다.** 하나는 엔진 정책 메시지(도메인 `HSK Dual-Market Policy`), 하나는 컨트랙트가 검증할 주문 메시지(도메인 `HSK Smart Execution`)입니다. 133과 메인넷 기록에서는 스크립트가 테스트 키로 서명했습니다. 로컬 포크 화면에서는 지갑이 `eth_signTypedData_v4`로 서명합니다. (AUTH:82-97, EXE:25-36, `scripts/demo/retail_testnet.py:159-163`, `frontend/src/fork.ts:190-205`)
3. **체인과 배포를 확인합니다.** 체인 번호, 배포 코드 해시, 운영자 주소가 서명된 권한서와 다르면 멈춥니다. 133에서는 토큰·풀·라우터·견적기 주소도 설정과 맞아야 합니다. (AUTH:164-185, AUTH:36-56)
4. **주문마다 권한과 서명을 다시 확인합니다.** 자동 실행 허용, 허용 지갑, 수량 상한, 기한, 두 서명 복원, 체인에 이미 체결된 양을 봅니다. (AUTH:187-210)
5. **견적을 한 블록에 고정합니다.** 최신 블록 번호를 정하고 그 블록에서 QuoterV2 `quoteExactInputSingle`/`quoteExactOutputSingle`을 부릅니다. 탐색에 필요한 수량을 먼저 뽑아 병렬로 묻고, 기본 1.5초 안에 못 받으면 `QUOTE_WINDOW_EXPIRED`입니다. (AUTH:218-241, AUTH:264-265, `backend/app/quote_engine/window.py:16-59`)
6. **엔진이 후보를 계산합니다.** DEX 단독, 직접, 여러 주문, 부분, 혼합 후보를 만들고 양쪽 하한을 넘는 것만 남깁니다. 남는 후보가 없으면 `NO_BETTER_ROUTE`로 멈춥니다. (SRCH:47-221, AUTH:266-268)
7. **실행 계획을 만듭니다.** 다리(leg)별 수량·대금·수수료를 채우고, 계획 번호를 `keccak(컨트랙트 주소, 견적 블록 해시, 인코딩한 인자)`로 만듭니다. 기한은 만든 때부터 30초 이하입니다. (EXE:80-119, AUTH:270-277)
8. **기준 견적을 tx에 고정합니다.** 각 다리의 DEX 견적을 `benchmarks`로 넣어 `settleQuoted`로 인코딩합니다. (AUTH:278-280)
9. **보내기 전에 미리 실행합니다.** 견적 블록이 아직 최신인지, L1 비용이 확인됐는지 보고, 같은 tx를 eth_call로 돌려 결과가 1(체결)일 때만 가스를 추정합니다. 예산을 넘거나 그 사이 새 블록이 나오면 거절합니다. 가스 가격은 실제 추정치와 1% 안으로 맞을 때까지 최대 4번 다시 매깁니다. (EXE:122-156, AUTH:286-320)
10. **운영자 키가 서명해 보냅니다.** (`scripts/demo/retail_testnet.py:171-173`)
11. **컨트랙트가 다시 검사하고 정산합니다.** `settleQuoted`가 견적을 다시 계산해 고정값과 대조하고, `settle`이 계획·서명·한도·수수료·DEX 대비 개선을 검사한 뒤 토큰을 옮깁니다. (QRS:16-31, SOL:80-91, SOL:93-165, OV:82-107, MKT:76-84, SOL:193-202)
12. **영수증을 계획과 대조합니다.** 상태, 정규 블록, 발신자, 입력 바이트, `PlanResult`, 주문별 `OrderFilled` 수량을 하나씩 맞춥니다. (EXE:159-194)

### 기관 주문 경로 (요약)

1. 브라우저가 주문 커밋 해시에 EIP-191 메시지 서명을 하고, 서버 공개키로 봉인(`crypto_box_seal`)해 보냅니다. (`frontend/src/privateOrder.ts:93-106`, `backend/app/institutional/private.py:59-79`)
2. 기관 서비스가 봉투를 열어 서명·범위·기한을 확인합니다. 지속 주문장은 기록을 AES-GCM으로 암호화해 저장합니다. (`backend/app/institutional/api.py:96-114`, `backend/app/institutional/private.py:104-130`, `backend/app/institutional/book.py:61-71`)
3. 맞은 체결로 위임서(Mandate)를 만들고 기관 키가 EIP-712로 서명합니다. 브라우저 키나 스크립트 키로 서명하고, 운영자 키와는 다른 키입니다. 다만 133 기록에서는 한 스크립트가 운영자·기관·상대 키를 모두 가졌습니다. (`frontend/src/privateOrder.ts:137-175`, `scripts/demo/institution.py:167-175`, `backend/app/institutional/settlement.py:69-70`, RM:215)
4. 상대는 최종 체결 목록 해시에 `personal_sign`으로 서명합니다. (ISS:89-91, ISS:108)
5. `InstitutionalSettlement.settle`이 두 종류 서명과 한도를 검사하고 맞교환합니다. 호출자 제한은 없고, 권한은 서명뿐입니다. (ISS:94-132)

---

## 2. 컨트랙트 검사 목록

### 2.1 서명 방식

| 무엇 | 방식 | 도메인 또는 접두어 | 검증 위치 |
| --- | --- | --- | --- |
| 리테일 정산 주문 | EIP-712, `Order` 18필드 | name `HSK Smart Execution`, version `1`, chainId, verifyingContract | 체인: OV:33-37, OV:49-58, OV:95-102 |
| 리테일 정책 메시지 | EIP-712 | name `HSK Dual-Market Policy`, version `1`, chainId, verifyingContract | 백엔드만: AUTH:82-89, AUTH:199 |
| 로컬 샌드박스 주문 | EIP-712 | name `HSK Smart Execution Sandbox`, chainId 31337 | 백엔드만: `backend/app/orderbook/signatures.py:8-13` |
| 기관 위임서 | EIP-712, `Mandate`(상대 목록은 `keccak(abi.encodePacked)`) | name `HSK Institutional Settlement`, version `1` | 체인: ISS:33-40, ISS:66-87, ISS:106 |
| 기관 상대의 체결 확인 | EIP-191 `personal_sign`, 내용은 `"HSK final institutional fills v3"`, chainId, 컨트랙트, 위임서 해시, 체결 목록 | `\x19Ethereum Signed Message:\n32` | 체인: ISS:90-92, ISS:108, ISS:118 |
| 지갑 소유 확인, 계획 승인 | EIP-191 `personal_sign` | 없음 | 백엔드: `backend/app/agent/plans.py:43-45`, `frontend/src/OrderChat.tsx:364`, `frontend/src/AgentQuery.tsx:27` |

체인 위 서명 검증은 모두 `ecrecover`입니다. 길이 65바이트, v는 27 또는 28, s는 곡선 차수 절반 이하만 받습니다. (OV:95-102, ISS:139-146) 지갑 해시와 컨트랙트 해시가 같은지는 고정 벡터로 맞춥니다. (`contracts/test/Vectors.t.sol:7-53`, `contracts/script/check_vectors.py`)

### 2.2 리테일 정산 경로 (실행 순서)

| 오류 / 결과 | 무엇을 검사하나 | 위치 | 이를 깨는 테스트 |
| --- | --- | --- | --- |
| `InvalidPlan` | `settleQuoted` 호출자가 운영자인지, 기준 견적 개수 = 다리 수, 1~8개 | QRS:17-20 | `testNonOperatorCallerReverts`, `testFewerBenchmarksThanLegsReverts`, `testMoreBenchmarksThanLegsReverts`, `testNineLegsReverts`, `testEmptyPlanAndBenchmarksReverts` (`QuotedRetailSettlement.t.sol:237-309`) |
| `QuoteChanged` | 다리마다 정산 순간 QuoterV2 견적이 고정값과 정확히 같은지 | QRS:21-25 | `testQuoteChangedOnPrimaryLegReverts`, `testQuoteChangedOnCounterpartyLegReverts`, `testQuoteChangedOnHybridPlanReverts`, `testStaleBenchmarkWithUnchangedMarketReverts` (`QuotedRetailSettlement.t.sol:182-212`) |
| `QuoteChanged` | 남은 물량이 있으면 그 물량의 견적이 `dexCashLimit`과 정확히 같은지 | QRS:26-29 | `testWrongDexCashLimitOnHybridReverts`, `testHybridRateMoveAfterPinningReverts` (`QuotedRetailSettlement.t.sol:218-235`) |
| `Forbidden` | 호출자가 운영자, 정지 아님, 재진입 아님 | SOL:81 | `testInvalidMarketRecipientOperatorAndPause` (`Settlement.t.sol:261`) |
| `InvalidPlan` | 계획 번호 0 아님, 이미 체결한 번호 아님, 실행 기한 안, 다리 1~8개 | SOL:82-85 | `testPartialMultiAndReplay` (`Settlement.t.sol:126`) |
| `InvalidPlan` | DEX 물량과 DEX 한도가 같이 0이거나 같이 0 아님, DEX 물량이 있으면 첫 주문이 `allowDex` 서명 | SOL:97 | `testSignedExecutorAndResidualPermission` (`Settlement.t.sol:321`) |
| `InvalidMarket` | 다리마다 토큰 방향이 이 컨트랙트의 WHSK/USDT와 맞는지 | SOL:106-108 | `testInvalidMarketRecipientOperatorAndPause` |
| `InvalidPlan` | 반대 다리는 첫 주문과 반대 방향, 수량·대금 0 아님, 같은 소유자 중복 없음 | SOL:109-113 | 직접 깨는 테스트 없음 |
| `InvalidOrder` | 소유자·받는 주소가 0이나 컨트랙트 자신 아님, 금액 0 아님, `orderKind`·`executionPriority` 0 또는 1, 지정 실행자 일치 | OV:84-88 | `testInvalidMarketRecipientOperatorAndPause`(받는 주소 0), `testSignedExecutorAndResidualPermission` |
| `InactiveOrder` | `validAfter` 이후, `deadline` 이전, 취소 안 됨, nonce 무효화 안 됨, nonce가 다른 주문에 묶이지 않음 | OV:90-94 | `testExpiryAndCancellation`, `testBoundNonceAndFutureOrder` (`Settlement.t.sol:221`, `:306`) |
| `InvalidSignature` | 65바이트, v 27/28, 낮은 s, `ecrecover` = 소유자 | OV:95-102 | `testSignatureDomains` (다른 체인, 다른 컨트랙트, 필드 변조). 길이·높은 s 분기 테스트는 없음(RM:288) |
| `FillLimit` | 체결량이 0보다 크고 남은 서명 수량 이하, 부분 체결 불허면 전량 | OV:103-106 | `testPartialDisabledAndFeeCap` (`Settlement.t.sol:195`) |
| `FeeLimit` | 수수료가 0이 아니면 수령 주소가 있고, `maxFeeAmount × 체결량 / 전체` 이하 | SOL:119-123 | `testPartialDisabledAndFeeCap` |
| `QuoteUnavailable` | 견적 호출에 가스 45만 상한. 결과 0이거나 가격이 범위 끝에 닿으면 실패 | MKT:33, MKT:56-69 | `testQuoteFailure` (`Settlement.t.sol:188`) |
| `InvalidPlan` | 반대 다리 수량·대금 합계 = 첫 주문 직접 수량·대금 | SOL:127 | 직접 깨는 테스트 없음 |
| `NoTrade` (되돌리지 않음) | 다리마다 수수료 반영 후 서명한 한도가격 이상, DEX 견적보다 엄격히 나음, 차이가 `minImprovementAmount` 이상. 반대 주문 없는 단독 DEX 거래도 체결 없음 | SOL:101, SOL:125, SOL:129-135, SOL:172-181 | `testNoTradeAndFallbackPolicy`, `testHardPriceLimit`, `testRetainsPreExistingBalancesAndHonorsImprovementFloor` |
| `TransferMismatch` | 이체마다 반환값과 양쪽 잔액 변화가 정확히 그 금액인지. 스왑 전후 잔액, 받은 양 ≥ 한도, 쓴 양 ≤ 예산 | MKT:71-84, MKT:87-110 | `testUnfundedOrRevokedRestores`, `testAtomicRouterFailure` (`Settlement.t.sol:282`, `:178`) |
| `Uneconomic` | 실제 스왑 결과를 넣고 다리마다 개선 조건을 한 번 더 | SOL:157-160 | 직접 깨는 테스트 없음 |
| `PriceLimit` | 지급 직전, 판매자 순수령 ≥ 한도, 구매자 총지출 ≤ 한도 | SOL:193-198 | 되돌림을 확인하는 테스트 없음(RM:293). 한도 위반은 보통 앞 단계에서 `NoTrade`가 됨 |

정산이 체결되면 계획 번호를 기록하고(SOL:88), 주문 해시별 체결량과 nonce→주문 해시 묶음을 갱신합니다(SOL:167-170). 체결 없음이면 계획 번호를 기록하지 않습니다(SOL:88).

### 2.3 배포·관리·취소

| 오류 | 검사 | 위치 |
| --- | --- | --- |
| `Forbidden` | 생성자: admin·operator 0 아님, 수수료 수령 주소가 컨트랙트 자신 아님 | SOL:67-72 |
| `InvalidMarket` | 생성자: 체인 177이면 시장 주소 5개가 고정값과 같아야 함. 토큰 둘이 다르고 코드가 있음. 라우터와 견적기의 factory가 같고 `getPool(WHSK, USDT, 3000)`이 그 풀 | MKT:14-24, MKT:38-54 |
| `Forbidden` | `setPaused`는 admin만 | SOL:74-78 |
| `InvalidOrder` | `cancelOrder`는 소유자만, `cancelAsExecutor`는 그 주문의 지정 실행자만 | OV:60-75 |
| (검사 없음) | `invalidateNonce`는 누구나 자기 nonce만 | OV:77-80 |

### 2.4 기관 정산 (`InstitutionalSettlement.settle`)

| 오류 | 검사 | 위치 |
| --- | --- | --- |
| `InvalidBatch` | 생성자: 자산과 현금 토큰이 다르고 코드가 있음 | ISS:58-64 |
| `InvalidBatch` | 재진입 아님, 같은 `intent` 처음, 체결 1~4개, 상대 서명 수 = 체결 수, 토큰 주소 일치 | ISS:100-104 |
| `Expired` | `block.timestamp ≤ expiry` | ISS:105 |
| `Unauthorized` | 위임서 서명이 기관 주소로 복원되는지(65바이트, 낮은 s, v 27/28) | ISS:106, ISS:139-146 |
| `InvalidBatch` | 상대가 기관 자신 아님, 수량·대금 0 아님, 상대 중복 없음 | ISS:112-113 |
| `CounterpartyNotPermitted` | 상대가 서명한 목록에 있음 | ISS:114, ISS:134-137 |
| `LimitPriceBreached` | 매수면 대금 ≤ 수량 × 한도, 매도면 대금 ≥ 수량 × 한도 | ISS:115-117 |
| `Unauthorized` | 상대마다 체결 목록 해시에 서명 | ISS:118 |
| `QuantityMismatch` | 체결 합계 = 서명 수량 | ISS:121 |
| `TransferFailed` | 이체 반환값과 양쪽 잔액 변화 | ISS:148-155 |

기관 컨트랙트에는 '체결 없음' 결과가 없고, 어긋나면 모두 되돌립니다. 관리자·정지 기능도 없습니다(ISS:58-64). 133 거부 5건은 RM:267-277 참고.

---

## 3. 엔진·모델

### 3.1 엔진이 계산하는 것

- **반대 주문 고르기.** 반대 방향, 다른 주문자, 기한 안, 남은 양 있음, 가격이 맞는 주문만 남깁니다. 가격이 좋은 순, 같은 가격은 들어온 순으로 정렬합니다. (SRCH:47-58)
- **탐색 한계.** 반대 주문 7개, 조합 128개, 2초까지만 봅니다. 결과에 `truncated`와 `globalOptimum: False`를 붙입니다. (SRCH:20-24, SRCH:156-200, SRCH:208-221)
- **후보 종류.** `DEX_ONLY`(참고용), `DIRECT_MATCH`, `MULTI_ORDER_MATCH`, `PARTIAL_AND_KEEP`, `HYBRID_MATCH`. 혼합은 `allowDex`, 부분 후 남기기는 `allowPartial`이고 지정가일 때만 만듭니다. (SRCH:103-121, SRCH:189-196)
- **참가자별 하한.** 판매자는 `max(한도 + 비용, DEX 견적 + 비용 + max(1, 최소 개선))` 이상을 받아야 하고, 구매자는 그 반대입니다. (`backend/app/economics/bounds.py:39-44`)
- **수수료.** 필요 수입 = 운영자 비용 + 최소 이익(기본 0)입니다. 참가자에게 똑같이 나누고 각자 서명한 상한에서 멈춥니다. (`backend/app/economics/fees.py:6-48`, AUTH:255)
- **가격 배분.** 모든 서명 한도를 먼저 채운 뒤, 첫 주문의 개선과 반대쪽 개선 합계가 비슷해지게 1 μUSDT 단위로 옮깁니다. (`backend/app/economics/bounds.py:66-96`)
- **고르는 기준.** 총 개선 → 양쪽 차이가 작은 쪽 → 체결량 큰 쪽 → 다리 수 적은 쪽. (SRCH:224-233)
- **오프체인 검사 반복.** 계획을 만들 때 수량, 최소 개선, 수수료 상한을 컨트랙트와 같은 식으로 먼저 봅니다. (EXE:96-104)

### 3.2 로컬 모델이 부를 수 있는 것과 없는 것

모델이 닿는 경로는 네 갈래이고, 서로 다른 파일입니다.

| 경로 | 모델 | 부를 수 있는 도구 | 못 하는 것과 그 장치 | 근거 |
| --- | --- | --- | --- | --- |
| 코파일럿 대화 `/agent/chat/stream` | qwen3:1.7b | `get_pool_state`, `get_pool_activity`, `get_price_impact`, `get_pool_twap`, `get_market_price_gap`, `analyze_pool_risk`, `compare_execution_routes`, `read_order`, `read_wallet`, `prepare_order`, `respond_to_order_question` (11개) | 이번 턴의 도구와 인자는 서버 규칙이 정합니다. 모델 인자가 서버 값과 다르면 `TOOL_NOT_AUTHORIZED`로 모델 선택을 버리고 서버 계획대로 부릅니다. 모델 출력은 도구 이름 목록(최대 3개)만 받습니다. 기관 화면은 모델을 부르지 않습니다 | COP:14-26, `backend/app/agent/copilot_intent.py:78-140`, COP:65-95, COP:255-269, COP:335-336, MAIN:614-615 |
| 주문 대화 초안 `/agent/order-chat` | qwen2.5:3b | 초안 필드만 | 확인을 눌러도 폼만 바뀌고 서명은 사용자가 합니다(F2 A13 참고) | `backend/app/agent/order_chat.py:471`, RM:76 |
| 계획 검토 `/agent/review` | qwen3:1.7b | `optimize_order`, `verify_fee_recovery`(MCP stdio 도구), `validate_plan` | 모델에게는 상태 문자열(CHECKED 등)만 돌려줍니다. 인자가 있거나 목록 밖 이름이면 `UNAUTHORIZED_TOOL`. `validate_plan`이 CHECKED가 아니면 결정은 `NEEDS_DATA`로 내려갑니다. 결과에 `executionAuthorized: False`. 모델이 설정돼 있으면 Bearer 토큰 필요 | MAIN:112-151, ORC:175-257, `backend/app/agent/mcp_server.py:8-15` |
| 도구 플래너 `/agent/ask` | 주입된 planner | 11개 이름 중 `request_execution`을 뺀 것, 한 번에 5개 이하 | 목록 밖이면 `UNAUTHORIZED_TOOL`, 기본 도구 하나만 실행 | `backend/app/agent/tools.py:12-24`, `tools.py:46-67` |

공통 제한:

- 모델 주소는 `http://localhost`·`127.0.0.1`·`::1`에 포트가 있는 형태만 받습니다. 이름에 `cloud`가 들어간 모델은 거부합니다. (ORC:53-60, ORC:147-154)
- 온도 0, `think: False`, 문맥 2048 토큰, 한 번에 한 요청입니다. (ORC:27, ORC:84-86, ORC:120-123)
- 계획 검토가 '진행'을 내면 계획이 저장되고, 주문자가 그 계획 해시에 `personal_sign`을 해야 실행됩니다. 이 승인은 MOCK·FORK 모드에서만 받습니다. (`backend/app/agent/plans.py:11-54`)
- 서명·전송·등록·체결 도구는 어느 목록에도 없습니다. (COP:14-26, `tools.py:12-24`)

### 3.3 가드레일과 그 테스트

- 송금, 출금, 토큰 승인, 대리 서명·등록, 메인넷 거래, 남의 주소 잔액 조회를 정규식으로 먼저 걸러냅니다. 걸리면 도구도 모델도 부르지 않습니다. (`backend/app/agent/guardrails.py:14-59`, `copilot_intent.py:80-81`, COP:234-240)
- `backend/tests/test_copilot_guardrails.py` 39개: 거절 문장 10종 × 두 대화 경로 = 20, 기관 경로 1, 공손한 바꿔 말하기 8, 허용 문장 9, 자기 주소 허용 1. 거절 경로에서 `llmCalls == 0`을 확인합니다. (`test_copilot_guardrails.py:12-95`, `:50`)
- 모델 인자가 서버 값을 벗어나면 거부되는지: `test_model_chunks_reject_noticeable_scope_changes` (`backend/tests/test_retail_copilot.py:25-42`).
- 모델이 목록 밖 문장("invented 99 USDT")을 내도 화면 이벤트에 나오지 않는지: `test_retail_copilot.py:45-80`.
- 실행 요청이 섞인 도구 묶음은 하나도 실행하지 않는지: `test_disallowed_batch_does_not_run_any_handler` (`backend/tests/test_agent_review.py:122-129`), `test_planner_scope` (`backend/tests/test_monitor_tools.py:67-76`).
- 모델에게 상태만 보내는지: `test_multiturn_only_sends_status_and_enforces_decision` (`test_agent_review.py:14`).

거절 문장은 안내일 뿐이고, 막는 장치는 도구 목록과 인자 대조입니다(F2 A12 참고).

---

## 4. 테스트

TR:5-13의 516개(Solidity 54, 메인넷 포크 10, pytest 407, Playwright 45)를 파일에서 다시 셌습니다. 커밋 `596b5cd` 이후 `contracts/`, `backend/`, `tests/e2e/`에 바뀐 파일은 없습니다(`git diff --stat 596b5cd HEAD`). pytest는 `--collect-only`로 407개, Playwright는 `--list`로 45개를 확인했고, 이번에 다시 실행하지는 않았습니다.

### 4.1 Solidity (`contracts/test/`)

| 파일 | 개수 | 다루는 것 |
| --- | --- | --- |
| `Settlement.t.sol` | 19 | 기본 `settle`의 가드 대부분, 부분·여러 주문·재사용, 혼합 매도·매수 환불, 체결 없음, 라우터 실패 시 원자성, 견적 실패, 서명 도메인, 취소, nonce 묶음, 퍼즈 1개(`testFuzzPartialBounds`, :346) |
| `QuotedRetailSettlement.t.sol` | 14 | 133·메인넷에 배포한 컨트랙트. `QuoteChanged` 6가지, 호출자·개수·다리 수 경계 |
| `InstitutionalSettlement.t.sol` | 13 | 위임서 서명, 한도, 수량, 만료, 상대 목록, 마지막 다리 실패 시 전체 되돌림 |
| `MandateEnforcement.t.sol` | 5 | 기관 한도·수량·상대·위조 서명·두 번 정산 |
| `Invariants.t.sol` | 1 | 무작위 체결·취소 반복 뒤 잔액·수수료 회계 일치. 96회 × 깊이 24 (`foundry.toml:10-13`) |
| `Math.t.sol` | 1 | FullMath 반올림 |
| `Vectors.t.sol` | 1 | 지갑과 같은 주문 해시 |
| 소계 | **54** | TR:7과 같음 |
| `Fork.t.sol` | 10 | 메인넷 블록 30,592,078 포크, 실제 HSKSwap 풀. `HSK_FORK_TEST` 없으면 건너뜀(:18). TR:8과 같음 |

### 4.2 pytest (`backend/tests/`, 407개)

| 묶음 | 파일(개수) | 합계 |
| --- | --- | --- |
| 탐색·경제성 | `test_optimizer`(39), `test_mock_costs`(8), `test_live_cost_estimate`(6), `test_replay_direction`(4), `test_proposal_comparison`(2) | 59 |
| 실행·정산 | `test_onchain_cancel_failures`(13), `test_testnet_retail_authorization`(8), `test_retail_quote_precision`(8), `test_preflight_lag`(5), `test_execution_trace`(5), `test_authorized_recovery`(2), `test_testnet_market_admission`(1), `test_approval_reuse`(1), `test_onchain_cancel`(1) | 44 |
| 모델·코파일럿 | `test_copilot_guardrails`(39), `test_copilot_context_fixes`(20), `test_order_chat`(12), `test_agent_review`(10), `test_copilot_market`(8), `test_monitor_tools`(6), `test_retail_copilot`(5), `test_institution_copilot`(3), `test_pool_assistant`(2) | 105 |
| 기관 | `test_private_market`(33), `test_shared_institutional_book`(27), `test_hsk_market`(11), `test_institution_recovery`(6), `test_institution_from_book`(5), `test_institutional_mandate`(3), `test_institution_service`(2) | 87 |
| 기록 파일·문서 숫자 대조 | `test_readme_numbers`(44), `test_retail_trades_133`(22), `test_institution_trades_133`(11), `test_institution_refusals_133`(6), `test_retail_refusals_133`(5), `test_retail_testnet_evidence`(3) | 91 |
| 기타 | `test_book`(11), `test_network`(6), `test_mock_labels`(3), `test_frontend_testnet_addresses`(1) | 21 |

눈여겨볼 것: `test_optimizer.py:89-125`는 직접 체결 가격 배분을 전수 탐색과 24가지 경우로 대조합니다. `test_preflight_lag.py:42-56`은 견적 블록 신선도 규칙(지연 0, 지연 허용, 재구성된 블록)을 봅니다.

### 4.3 Playwright (`tests/e2e/`, 45개)

| 파일 | 개수 | 다루는 것 |
| --- | --- | --- |
| `dual-market.spec.cjs` | 16 | 리테일 주문 티켓, 재견적 중 표시, 기관 공유 주문장 부분 체결·취소, 지갑 RPC 안내 |
| `workspace.spec.cjs` | 10 | 지갑 → 타입 데이터 검토 → 저장 → 취소, 체인 변경 시 서명 검토 무효화, 비경제적 즉시 주문 미실행, 사전 주문, 자동 체결 |
| `guardrail-gaps.spec.cjs` | 7 | 잘못된 체인 지갑 안내, 31337 서명 거부, 빈 지갑 문구, 서버 오류 문장. 별도 빌드가 필요해 TR:11의 두 번째 실행에서 돌림 |
| `order-chat.spec.cjs` | 6 | 초안 충돌 해결, 후속 질문, 스트림 진행 표시 |
| `testnet-receipts.spec.cjs` | 3 | 133 영수증 카드, 매수·매도 판정, 133 잔액 |
| `signed-payload.spec.cjs` | 2 | 응답을 잃어도 두 번째 서명·주문을 만들지 않음 |
| `institutional-trading.spec.cjs` | 1 | 기관 지정가 데스크 검토와 정산 |

CI는 없고 외부 감사는 받지 않았습니다(F2 C1, C8 참고).

---

## 5. 기술 FAQ (faq-v2에 없는 15문항)

### T1. 주문 서명은 어떤 방식입니까?

**답:** EIP-712 타입 데이터입니다. 도메인에 이름, 버전, 체인 번호, 정산 컨트랙트 주소가 들어가고, 주문 필드 18개를 그대로 서명합니다. 실제 정산 경로에서는 엔진이 보는 정책 메시지와 컨트랙트가 검증하는 주문 메시지에 한 번씩, 두 번 서명합니다. 지갑 쪽 해시와 컨트랙트 해시가 같은지는 고정 벡터 테스트로 맞춥니다.

**근거:** OV:6-25, OV:33-37, OV:49-58, EXE:25-36, AUTH:82-97, AUTH:198-200, `contracts/test/Vectors.t.sol:7-53`, `frontend/src/fork.ts:198-201`. 다른 체인·다른 컨트랙트 재사용은 F2 A7 참고.

### T2. 스마트 컨트랙트 지갑이나 변형한 서명도 받습니까?

**답:** 컨트랙트 지갑은 받지 않습니다. 검증은 `ecrecover` 하나이고 EIP-1271 경로가 없습니다. 서명은 65바이트, v는 27이나 28, s는 곡선 차수의 절반 이하만 받아서 같은 서명을 변형해 다시 내는 길을 막습니다. 다만 길이와 높은 s 분기를 일부러 깨는 테스트는 아직 없습니다.

**근거:** OV:95-102, ISS:139-146, RM:288

### T3. 서명은 했는데 컨트랙트가 강제하지 않는 필드가 있습니까?

**답:** 있습니다. `immediate`, `allowDexFallback`은 서명 해시에만 들어가고, `executionPriority`는 0이나 1인지만 봅니다. 즉시 주문을 부분 체결하지 않는 규칙은 백엔드가 계획을 만들 때 검사합니다. `allowDex`, `partiallyFillable`, `allowedExecutor`, `maxFeeAmount`, `minImprovementAmount`는 컨트랙트가 직접 검사합니다.

**근거:** OV:17-24, OV:34, OV:87, OV:104, SOL:97, SOL:119-123, SOL:177, SOL:180, EXE:98, SOL:24(`tryFallback`은 예약 필드)

### T4. nonce와 재사용은 어떻게 막습니까?

**답:** nonce는 순서가 없습니다. 주문이 처음 체결될 때 그 nonce가 그 주문 해시에 묶이고, 같은 nonce로 서명한 다른 주문은 그 뒤로 `InactiveOrder`입니다. 같은 주문은 주문 해시별 체결량으로 서명 수량까지만 더 체결되고, 체결된 계획 번호는 다시 쓸 수 없습니다. 사용자는 `invalidateNonce`로 nonce를 미리 끊을 수 있습니다.

**근거:** OV:38-41, OV:77-80, OV:90-94, OV:103-106, SOL:167-170, SOL:82-85, SOL:88, `contracts/test/Settlement.t.sol:306-319`(`testBoundNonceAndFutureOrder`), `Settlement.t.sol:126`(`testPartialMultiAndReplay`)

### T5. 운영자가 `settleQuoted` 대신 `settle`을 바로 부르면 어떻게 됩니까?

**답:** 부를 수 있습니다. `settle`은 운영자 전용 public 함수라 배포한 컨트랙트에도 열려 있고, 그 경로에는 계획 때 견적과 같은지 고정하는 `QuoteChanged` 검사가 없습니다. 다만 `settle` 안에서도 정산 순간 견적을 다시 읽어, 양쪽이 서명한 한도와 최소 개선을 넘는지는 똑같이 검사합니다. 백엔드는 항상 `settleQuoted`로 인코딩합니다.

**근거:** SOL:80-81, QRS:16-31, SOL:124, SOL:134-135, SOL:157-160, AUTH:278-280, `contracts/test/QuotedRetailSettlement.t.sol:215-217`(26-29줄이 없으면 `settle()`이 DEX 한도 1을 받는다는 주석)

### T6. 남은 물량은 SwapRouter02로 어떻게 처리합니까?

**답:** 첫 주문이 DEX 사용을 서명했을 때만 같은 tx 안에서 스왑합니다. 컨트랙트가 사용자에게서 필요한 만큼만 받아 라우터에 그 금액만 승인하고, `exactInputSingle`이나 `exactOutputSingle`을 부른 뒤 승인을 0으로 돌립니다. 쓰고 남은 돈은 사용자에게 돌려주고, 스왑 전후 잔액이 안 맞으면 전체를 되돌립니다. 이때 체인 위 견적 계산은 두 사람 직접 체결의 4번에서 6번으로 늘어납니다.

**근거:** SOL:97, SOL:148-156, SOL:183-191, MKT:87-110, IF:16-28, QRS:24-29, SOL:124, SOL:131, `Settlement.t.sol:143,150,178`, `contracts/test/Fork.t.sol:92,101`. 언제 혼합이 되는지는 F2 A15 참고, 가스는 F2 A10 참고.

### T7. 기준 가격으로 TWAP 대신 QuoterV2 견적을 쓰는 이유는 무엇입니까?

**답:** 비교하려는 값은 '지금 같은 크기를 HSKSwap에서 스왑하면 받는 금액'입니다. QuoterV2는 그 크기에 대해 풀 수수료와 가격 충격을 넣은 금액을, 정산 순간 풀 상태로 계산합니다. TWAP은 평균 가격이라 크기별 충격이 들어 있지 않습니다. TWAP은 지금 코파일럿 읽기 도구에만 있고, 괴리 한도로 정산 조건에 넣는 것은 F2 A5의 개선안입니다.

**근거:** MKT:56-69, IF:29-38, SOL:124, `backend/app/market_data/provider.py:136`, COP:18, F2 A5

### T8. 견적 호출이나 토큰 이체가 이상하면 어떻게 됩니까?

**답:** 견적 한 번에 가스 45만 상한을 걸고, 결과가 0이거나 풀 가격이 범위 끝에 닿으면 `QuoteUnavailable`로 전체를 되돌립니다. 이체는 할 때마다 보내는 쪽과 받는 쪽 잔액을 다시 읽어, 정확히 그 금액만큼 움직이지 않으면 `TransferMismatch`로 되돌립니다. 승인을 철회했거나 잔액이 모자란 경우도 같고, 테스트가 잔액이 그대로인지 확인합니다.

**근거:** MKT:33, MKT:63-68, MKT:71-84, MKT:107-109, `Settlement.t.sol:188`(`testQuoteFailure`), `Settlement.t.sol:282`(`testUnfundedOrRevokedRestores`), `Fork.t.sol:199`(`testForkRevertBenchmark`)

### T9. 엔진은 가능한 조합을 전부 봅니까?

**답:** 전부 보지 않습니다. 반대 주문을 가격, 들어온 순서로 정렬해 앞의 7개, 조합 128개, 2초 안에서만 봅니다. 결과에는 잘렸는지와 `globalOptimum: False`를 항상 붙입니다. 반대 주문 하나와의 가격 배분은 테스트가 전수 탐색 결과와 24가지 경우로 대조합니다.

**근거:** SRCH:20-24, SRCH:47-60, SRCH:156-200, SRCH:208-221, `backend/tests/test_optimizer.py:89-125`

### T10. 개선분과 수수료는 양쪽에 어떻게 나눕니까?

**답:** 먼저 운영자 비용과 최소 이익을 더해 필요한 수수료를 정합니다. 수수료는 참가자에게 똑같이 나누되 각자 서명한 상한에서 멈춥니다. 그다음 체결 가격을 옮겨 한쪽 개선과 반대쪽 개선 합계가 비슷해지게 맞추고, 모든 단위는 서명 한도 안에서 남김없이 나눕니다. 최소 이익 기본값은 0입니다.

**근거:** `backend/app/economics/fees.py:6-48`, `backend/app/economics/bounds.py:66-96`, SRCH:224-233, AUTH:255. 수익 모델은 F2 B4 참고.

### T11. 운영자 가스는 L1 데이터 비용까지 어떻게 계산합니까?

**답:** 가스 단위에 그 블록의 기본 수수료를 곱하고, 체인의 GasPriceOracle(`0x4200…000F`)에서 운영자 수수료와 L1 데이터 수수료를 견적 블록 기준으로 읽어 더합니다. 처음에는 측정값으로 매기고, 실제 계획의 `eth_estimateGas`로 다시 매겨 1% 안으로 맞을 때까지 최대 4번 반복합니다. 서명한 가스 예산은 상한이고, 넘으면 `GAS_BUDGET_EXCEEDED`로 멈춥니다.

**근거:** AUTH:29, AUTH:100-132, AUTH:286-292, AUTH:306-320, `backend/app/economics/measured.py:36-38`

### T12. tx를 보내기 전과 뒤에 백엔드는 무엇을 확인합니까?

**답:** 보내기 전에 견적 블록이 아직 최신인지 보고, 같은 tx를 eth_call로 먼저 돌려 결과가 '체결'일 때만 가스를 추정합니다. 예산을 넘거나 그 사이 새 블록이 나오면 거절합니다. 보낸 뒤에는 발신자, 입력 바이트, `PlanResult`, 주문별 `OrderFilled` 수량을 계획과 하나씩 대조하고, 하나라도 다르면 오류로 남깁니다.

**근거:** EXE:122-156, EXE:159-194, `backend/tests/test_preflight_lag.py:42-56`. 메인넷 1건에서 블록 지연을 허용한 사정은 F2 A16, A17 참고.

### T13. 코파일럿은 메인넷을 어떻게 읽습니까?

**답:** 공개 RPC에 조회 메서드만 보냅니다. 허용 목록은 `eth_call`, `eth_getLogs` 같은 11개뿐이고 tx 전송 메서드는 없습니다. 접속할 때 체인 번호가 177인지 확인하고, 읽을 때마다 블록 번호를 정한 뒤 끝나고 그 블록 해시가 그대로인지 다시 봅니다. 견적도 풀 상태를 읽은 그 블록과 해시에서 받은 값만 씁니다.

**근거:** `backend/app/blockchain/rpc.py:20-32`, `rpc.py:71-81`, `backend/app/market_data/provider.py:38-66`, `backend/app/agent/copilot_market.py:98-106`, `copilot_market.py:404-416`, `config/network/mainnet.json:3-4`

### T14. 화면에 나오는 숫자를 모델이 지어낼 수 있습니까?

**답:** 모델이 고르는 것은 도구 이름과, 허용한 이름 안에서의 보여 줄 순서뿐입니다. 모델 인자가 서버가 정한 값과 다르면 모델 선택을 버리고 서버 계획대로 도구를 부릅니다. 금액은 도구 결과에서 서버 문장 틀에 넣어 씁니다. 모델이 목록 밖 문장을 내면 버린다는 걸 테스트가 확인합니다.

**근거:** COP:76-95, COP:255-269, COP:196-227, COP:321-351, `backend/tests/test_retail_copilot.py:25-42`, `test_retail_copilot.py:45-80`

### T15. 프런트엔드는 무엇과 통신합니까?

**답:** 브라우저는 `/engine`으로 백엔드(FastAPI, 8765)를, `/institution-api`로 기관 서비스(8770)를 부릅니다. 잔액과 견적 표시는 viem으로 메인넷과 테스트넷 RPC를 직접 읽습니다. 지갑에는 주문 서명(`eth_signTypedData_v4`), 소유 확인 서명(`personal_sign`), 로컬 포크의 토큰 승인 tx만 요청하고, 정산 tx는 보내지 않습니다.

**근거:** `frontend/vite.config.ts:78-86`, `scripts/integration/nginx.conf:18-33`, `frontend/src/network.ts:20`, `network.ts:43`, `frontend/src/fork.ts:176-181`, `fork.ts:198-201`, `frontend/src/OrderChat.tsx:364`, `frontend/src/AgentQuery.tsx:27`, RM:128

---

## 6. 덱·대본에 올릴 후보

| # | 문장 그대로 | 넣을 곳 | 근거 |
| --- | --- | --- | --- |
| 1 | "견적은 컨트랙트가 HSKSwap QuoterV2를 직접 불러 다시 계산하고, 토큰을 옮길 때마다 양쪽 잔액도 다시 읽습니다." | 슬라이드 3 체인 검사, 화면 작은 글씨 | MKT:56-69, MKT:76-84, QRS:21-29 |
| 2 | "모델이 고르는 것은 도구 이름뿐입니다. 화면의 숫자는 도구 결과에서 서버가 씁니다." | 슬라이드 4 모델에는 키가 없다, 말할 문장 끝 | COP:76-95, COP:196-227, COP:335-336, `test_retail_copilot.py:80` |
| 3 | "모델 주소는 이 컴퓨터(localhost)만 허용하고, 기관 화면에서는 모델을 부르지 않습니다." | 슬라이드 4, 화면 텍스트 한 줄 | ORC:53-60, ORC:147-154, MAIN:614-615 |
| 4 | "보내기 전에 같은 tx를 eth_call로 먼저 돌려, 결과가 체결일 때만 운영자 키로 서명합니다." | 슬라이드 5 데모, 정산 장면 내레이션 | EXE:147-149, AUTH:293-304, `scripts/demo/retail_testnet.py:164-173` |
| 5 | "주문 서명(EIP-712) → 한 블록에 고정한 QuoterV2 견적으로 엔진이 후보 계산 → eth_call로 미리 실행 → 운영자가 settleQuoted 전송 → 컨트랙트가 견적·서명·한도를 다시 검사 → 영수증을 계획과 대조." | 새 백업 슬라이드 '구현 한 장'(백업 7) | 1절의 12단계 |

---

## 7. 코드와 문서가 다른 곳

1. **메인넷 실행 차단 플래그.** RM:140은 메인넷 실행 경로가 `HSK_ENABLE_MAINNET_TRADING`으로 꺼져 있고 쓰인 적 없다고 씁니다. 이 플래그는 `authorized.run()` 쪽 `check_team_pilot`에만 있습니다(AUTH:379-381, AUTH:507). 실제 메인넷 정산을 보낸 `scripts/demo/retail_mainnet.py`는 `prepare()`를 직접 불러 이 검사를 거치지 않고, `--live` 플래그로만 갈립니다(`retail_mainnet.py:345-393`, `:1092`). RM:140, RM:367의 "메인넷 배포 없음"은 PP:275-289 표에도 있는 낡은 문장입니다.
2. **177 신선도 규칙 주석.** AUTH:301-303은 "177은 항상 견적 블록이 최신이어야 한다"고 적었지만, `retail_mainnet.py:342-366`은 `--snapshot-lag-blocks`가 있으면 `authorized.preflight`를 바꿔 끼워 177에서도 지연을 허용합니다. 메인넷 2차 실행이 이 경로였습니다(F2 A16). 백엔드 코드는 그대로이고 주석만 실제 운영과 다릅니다.
3. **코파일럿 경계의 근거 테스트.** RM:112와 F2 A12는 코파일럿 도구 경계의 근거로 `tools.py:47`, `test_planner_scope`, `test_disallowed_batch_does_not_run_any_handler`를 듭니다. 이 둘은 `/agent/ask`(`tools.py`)와 `/agent/review`(`orchestrator.py`) 경로입니다. 화면의 코파일럿 대화(`/agent/chat/stream`)는 `copilot.py`의 `ToolChunks`·`arguments_match`가 막고, 그 테스트는 `test_retail_copilot.py:25-42`입니다. 주장 자체는 맞지만 가리키는 파일이 다릅니다.
4. **코파일럿 도구 수.** RM:108은 읽기 도구 9개와 초안 도구 1개를 적었지만, 코드에는 `respond_to_order_question`까지 11개입니다(COP:14-26).
5. **`QuoteChanged`가 언제나 적용되는 것처럼 읽히는 문장.** F2 A4의 "컨트랙트는 정산 순간 풀 견적이 계획 때와 정확히 같아야 진행합니다"는 `settleQuoted`로 부를 때만 맞습니다. 운영자는 `settle`도 직접 부를 수 있습니다(SOL:80). 그때도 정산 순간 견적 대비 개선 검사는 남습니다(T5).
6. **메인넷 포크 테스트가 부르는 컨트랙트.** `Fork.t.sol:20`은 `QuotedRetailSettlement`가 아닌 `Settlement`를 배포합니다. 그래서 포크 10개는 `settle`만 확인하고 `QuoteChanged`는 확인하지 않습니다. F2 C1의 "포크 10개는 실제 HSKSwap 메인넷 풀 상태에서 정산합니다"는 맞지만, 배포한 컨트랙트의 견적 고정까지 포크에서 본 것은 아닙니다. 그 부분은 모의 DEX를 쓰는 `QuotedRetailSettlement.t.sol` 14개가 봅니다(RM:36).
7. **남은 '대체 실행' 흔적.** `Settlement.sol`의 결과는 `NoTrade`, `Optimized` 둘뿐이고 `tryFallback`은 쓰지 않는 예약 필드입니다(SOL:24, SOL:33-36). EXE:175-176은 아직 결과 값 2를 기대하는 분기를 갖고 있습니다. 계획은 항상 `False`로 만들어서(EXE:108) 실행되지는 않습니다.
8. **가스 기록 파일이 옛 컨트랙트 기준.** `reports/gas/fork-call-traces.json`에는 지금 `Fork.t.sol`에 없는 `testForkSignedOnlyResearch()`와 결과 값 2(`fallback`, :129-130)가 있습니다. 이 파일의 시나리오별 가스(직접 575,243 등, :8-9)는 현재 코드의 값으로 인용하지 않는 쪽이 맞습니다.
9. **`FINAL_BUILD_REPORT.md`는 12/2 시점 그대로입니다.** "공개 메인넷 배포·실자산 거래는 시행하지 않았다"(`reports/FINAL_BUILD_REPORT.md:5`), "실제 모델 호출 수 0"(:16)은 이후 메인넷 배포·정산과 영상 속 모델 호출과 맞지 않습니다. 같은 문서의 포크 600 + 400 혼합 절감(양쪽 약 0.114 USDT, :11)은 F2 C6의 양쪽 +0.155 USDT와 다른 실행 값입니다. 발표에는 F2 C6 쪽을 씁니다.
10. **`implementation_gap.md`의 '아직 파일이 없다'.** `reports/implementation_gap.md:6`, `:17`은 `backend/app/agent/orchestrator.py`를 앞으로 만들 파일로 적었지만 지금은 있습니다(ORC:1-257). PART 0 감사 시점 문서라서 생긴 차이입니다.
11. **`PriceLimit` 인용.** 슬라이드 문구(`docs/demo-day/deck/slide-copy.md:124`, `:422`)는 한도가격 보장의 근거로 SOL:198 `PriceLimit`을 듭니다. 실제로 한도 위반은 대부분 앞 단계 SOL:177, SOL:180에서 `NoTrade`로 끝나고, `PriceLimit` 되돌림을 확인하는 테스트는 없습니다(RM:293). 보장 문장 자체는 맞습니다.
