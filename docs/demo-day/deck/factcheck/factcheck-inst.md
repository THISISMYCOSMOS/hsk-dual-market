# 기관 파트 팩트체크 (HSK OptimalMarket, HEAD 8cc1e7d)

핵심: 기관 코드는 **경로가 두 개**입니다. 슬라이드에서 섞으면 안 됩니다.
- **A. 앱 공용 기관 주문장** (`/institutional`, api.py, shared_book.py, demo.py). 영상과 133 정산 13건이 모두 이 경로에서 나왔습니다. 주문 행은 **평문 SQL**로 저장되고, 가격대별 합계는 인증 없이 공개됩니다(api.py:86-93).
- **B. 전용 기관 서비스** (service.py, book.py, compose.institution.yml). AES-256-GCM, RBAC, 중간가 분배, 다중 상대 조합, 자금 목표가 여기에 있습니다. 정산은 **MOCK 원장**뿐이고 체인 정산 기록은 없습니다.

빠른 테스트 6개 파일(test_institution_service, _copilot, _mandate, shared_institutional_book, institution_trades_133, institution_refusals_133)을 돌렸고 **52 passed**입니다.

## 주장별 표

| # | 주장 | 판정 | 출처 1 | 출처 2 | 슬라이드 문장 |
|---|---|---|---|---|---|
| 1 | 기관 주문 비공개 저장, AES-256-GCM 저장 시 암호화 | B 경로: 구현·검증됨. A 경로(133·영상): 틀림 | book.py:61-71 (AES.MODE_GCM, 96비트 nonce, AAD=레코드 ID), book.py:86-115 (SQLite), service.py:114 (32바이트 키 파일) | test_institution_service.py:94 (DB에 주소·자산명 평문 없음), :96 (틀린 키 거부), :99 (변조 탐지). 반대 증거: tables.py:131-146 (shared book 평문 컬럼), api.py:86 (인증 없는 depth) | "전용 기관 서비스는 주문·잔액·체결을 AES-256-GCM으로 암호화해 SQLite에 저장합니다(133 정산 경로는 제외)." |
| 2 | 기관별 접근 제어/RBAC | B: 구현·검증됨 (Bearer 토큰, trader/viewer 역할, 본인 주문만 조회). A: 브라우저 세션 토큰뿐 | service.py:120-130 (sha256(token)→principal, 401/403), :174-180, book.py:157-161 (owner 아니면 404) | test_institution_service.py:39 (viewer 403), :52/:56/:63 (타 기관 404), :46 (토큰 없음 401) | "기관 서비스는 토큰별 역할(trader·viewer)을 두고 각 기관은 자기 주문만 봅니다." |
| 3 | 엔진은 복호화 뒤 평문 계산, FHE/TEE/MPC 없음 | 맞음 (없음) | api.py:50-51 (원격 증명 요청 시 거부), private.py:98-103 (`attested=False`) | README.md:366 ("Simulated TEE", 하드웨어 격리 없음), SECURITY_MODEL.md:7, FINAL_REQUIREMENTS.md:23 | "서버가 복호화해 평문으로 매칭합니다. TEE·FHE·MPC는 쓰지 않습니다." |
| 4a | 두 기관 한도 사이에서 가격 탐색(예: 2,990/3,010 → 3,000) | B: 구현됨, 등분 규칙 단위 테스트는 경제 모듈에만 있음 | bounds.py:66-96 (서명 한도 안에서 양쪽 이득을 같게), fees.py:25-48; 2,990/3,010, 1 WETH로 직접 돌림 → gross 3,000.000000 USDT(수수료 0), 운영비 5 USDT면 매도자 순수령 2,997.5 | test_optimizer.py:93-127 (allocate/price_with_fees) | "전용 서비스는 두 서명 한도 사이 잉여를 양쪽에 똑같이 나눕니다(수수료 0이면 중간가)." |
| 4b | 133·영상의 기관 체결가 | 중간가 아님. 기존 호가(메이커) 가격, 가격·시간 우선 | shared_book.py:138-153 (fill price = maker price) | test_shared_institutional_book.py:33; 영상 자막 17 "fills at the bid's 7.80" (매도 한도 7.79) | "133 체결은 먼저 들어온 호가 가격으로 체결됐습니다." |
| 4c | 여러 주문 조합 | 구현·검증됨 (B: 상대 최대 4명, 상위 8개 조합. A 데모: 합성 상대 B–E 조합) | book.py:181-223, routing.py:49-81 | test_institution_service.py:31-37, :89 (매도 100 = 매수 50+50), 컨트랙트 fills ≤4 (ISS:101) | "한 주문을 상대 최대 4곳으로 나눠 채울 수 있습니다." |
| 5 | 지원 자산, WETH/USDT | WETH/USDT: B의 MOCK 원장에서만 (설계·모의). 133: test USD/test HKD뿐 | book.py:26 (WHSK/WETH/WBTC, 현금 USDT), markets.py:7-12 (WETH/USD·HKD, 가격 3000 하드코딩) | 133 fill-01..10 `pair: USD/HKD`, 자산 토큰 0xa065…0F48 / 현금 0x1F96…48Fa (DemoDeliveryToken, contracts/test/InstitutionalDemo.sol:38-39). WETH 테스트는 WETH/USD·HKD 로컬 주문장만 있음 (test_shared_institutional_book.py:72) | "온체인 기관 정산은 테스트 USD/HKD 토큰으로만 했습니다. WETH는 모의 원장 단계입니다." |
| 6 | 재무 최적화(100,000 USDT, 마감, USDT·WETH·GF Token, 상환성, 보유 하한) | 일부만 구현·검증됨. 상환성·RWA·GF Token·CPIC·지급 실행은 없음 | book.py:272-302 `goal()`: 목표 USDT + 마감 → 본인이 등록한 SELL 주문을 체결가능 조합으로 최대 16단계 가상 체결 후 롤백, FEASIBLE/SHORTFALL. 보유 하한은 `minimumRemainingLots`(book.py:174). `settlementTimeVerified=False`, 마감은 "지금 < 마감"만 확인 | test_institution_service.py:70-76, :85-86; e2e tests/e2e/institutional-trading.spec.cjs:176-177 (Funding 탭). UI: InstitutionalTrading.tsx:326-334, 686-760 (전용 서비스가 떠 있을 때만 보임, DualMarket.tsx:427) | "기관 화면에서 목표 현금과 마감을 넣으면 등록된 매도 주문으로 채울 수 있는지와 부족액을 모의로 계산합니다." |
| 7 | 컨트랙트 검사(위임 서명·한도·수량·허용 상대·만료), HSKSwap 비교 없음 | 구현·검증됨. HSKSwap 비교 없음 확인 | InstitutionalSettlement.sol (아래 목록) | test/InstitutionalSettlement.t.sol:102-257, test/MandateEnforcement.t.sol:69-85; 133 거부 5건 | "기관 컨트랙트는 기관이 서명한 위임서 범위(한도가·수량·만료·허용 상대)만 검사합니다." |
| 7b | 배포 위치 | 테스트넷 133만. 메인넷 없음 | institution-book-133.json: 0x52bE78f52492d6Ce4f0A0E39d32f0BA2396e211D (소스 검증), 이전 배포 0xa38805EF6a8B43123DE7b1F9DC6aD7A99FC9EF4b (institution-testnet-evidence.json) | shared/networks/settlement.json `177.institutionEnabled: false`; explorer-verification-133.json | "기관 정산 컨트랙트는 테스트넷 133에만 있습니다." |
| 8 | 133: 기관 12 + 거부 5, 전체 34 + 9 | 맞음 (README 셈). 체인상 기관 성공 tx는 13 | 직접 셈: 기관 = book-133 1 + fill-01..10 10 + 0xa388 1 = 12 (모두 status 1), refusal-05의 `firstSettlement` 1건이 추가로 성공(status 1). 거부 5건 모두 status 0 (Expired, CounterpartyNotPermitted, LimitPriceBreached, Unauthorized, InvalidBatch). 리테일 = trade-01..20 + retail-testnet-trade + -demo = 22, 거부 4 | pitch-prep.md:106 ("성공 tx는 13개, README는 12"), slide-copy.md:794, README.md:27-31 | "133에서 정산 34건(리테일 22·기관 12) 성공, 일부러 깬 9건 모두 거부." |
| 9 | 데모/UI에 기관 화면(블록 거래·재무) | 블록 거래 화면 있음. 재무 화면은 코드에만 있고 영상·캡처 없음 | 영상 OptiMarket-Demo-133 Timeline.md 1:03-1:32: USD/HKD 주문장 → 매도 7.79 → 7.80 체결 → 133 정산·잔액. Funding 장면 없음 | slide-copy.md:279 "기관 장면은 틀지 않습니다". docs/media: 08-institution-receipt.png, institution-order.gif, institution-settled-133.gif (재무 캡처 없음). 옛 영상 reports/hackathon-demo/Timeline.md 0:40-1:15: 기관 다중 상대·대기·자동 체결(MOCK 원장) | "기관 USD/HKD 주문이 앱 주문장에서 맞고 133에서 정산되는 장면이 영상에 있습니다." |
| 10 | 대화형 AI 공용, 키·전송 도구 없음 | 맞음. 같은 로컬 모델 설정 공유, 키·전송 도구 없음 | orchestrator.py:157-168 `configured()` (로컬 Ollama만), service.py:405-415 (기관 review/goal이 같은 orchestrator 사용), orchestrator.py:257 `executionAuthorized=False`, 도구는 인자 없는 조회 함수뿐(:176-178, :228-231) | 기관 채팅은 모델 미사용: service.py:252 `use_model=False`, main.py:615 (`private`면 model None); test_institution_service.py:66 `llmCalls == 0`; test_copilot_guardrails.py | "리테일과 기관이 같은 로컬 모델을 쓰고, 모델에는 키도 전송 도구도 없습니다." |
| 11 | HashKey HIP/HTP/HSP/OTC 연동 | 없음 (확인). HashKey Exchange 공개 시세 읽기만 있음 | demo.py:1 ("HTP access are not used"), routing.py:84 `MockInstitutionalAdapter`, README.md:352 | hsk_market.py:16,148-158 (api-pro.hashkey.com 공개 depth/exchangeInfo 읽기), test_hsk_market.py:94 (주문했다고 주장하지 않음); pitch-prep.md:259 (HSP 미사용) | "HashKey 기관 인프라(HTP·OTC 등) 연동은 없고, HashKey Exchange 공개 호가만 읽습니다." |

### 7번 컨트랙트 검사 목록 (contracts/src/InstitutionalSettlement.sol)
- :59-61 생성자: asset==cash 또는 코드 없음 → `InvalidBatch`
- :100-104 재진입, `used[m.intent]`(재정산), fills 0개 또는 4개 초과, 상대 서명 수 불일치, asset/cash 주소 불일치 → `InvalidBatch`
- :105 `block.timestamp > m.expiry` → `Expired`
- :106 + :139-145 기관 EIP-712 위임서 서명(ecrecover, high-s, v 검사) → `Unauthorized`. EIP-1271(컨트랙트 지갑) 없음
- :112 상대가 기관 자신이거나 qty/cash 0 → `InvalidBatch`; :113 중복 상대 → `InvalidBatch`
- :114 허용 상대 목록 밖 → `CounterpartyNotPermitted`
- :115-117 fill마다 한도가(매수 상한/매도 하한) → `LimitPriceBreached`
- :118 상대가 최종 fills 해시에 서명 → `Unauthorized`
- :121 합계 수량 ≠ 서명 수량 → `QuantityMismatch`
- :148-155 잔액 차이로 이체 확인 → `TransferFailed`
- 없는 것: HSKSwap/Quoter/Router 참조 0건, 가격 개선 검사 없음, 거래 금액 상한 없음(“trade limit”은 단가 한도만), 취소·관리자 기능 없음, 호출자 제한 없음.
- "위임 서명": 기관 자신의 키가 서명하고 운영자는 전달만. 133 기록은 스크립트 하나가 운영자·기관·상대 키를 모두 가졌음(tech.md:74).

## 슬라이드에 "설계" 또는 "향후"로 달아야 할 것
1. 133 정산 경로(공용 주문장)의 암호화 저장: 없음. AES-GCM은 전용 서비스(MOCK 원장)만. "133 기관 정산 = 암호화 주문"이라고 말하면 틀립니다.
2. 전용 서비스의 중간가 분배, 다중 상대 조합, 자동 매칭: 모의 원장(MOCK) 기준. 온체인 정산 연결은 향후.
3. WETH/USDT 기관 거래: 모의 원장 단계. 온체인 미검증.
4. 재무 최적화: 상환 가능성·RWA·GF Token·CPIC·실제 지급 실행은 없음(향후). 지금 있는 것은 목표·마감 기반 모의 자금 전망뿐.
5. TEE·원격 증명, 키 관리(KMS) 및 키 교체, KYC/AML, EIP-1271, 위임서 취소: 향후.
6. HashKey HTP/OTC/HSP/HIP 연동: 향후(현재 mock 어댑터).
7. 메인넷 기관 컨트랙트: 없음(향후).

## 계획서와 다른 숫자·사실
- 133 기관 성공 tx: 계획 12 vs 체인 13 (refusal-05의 사전 정산 포함). 34는 README 셈이라 "12"를 쓰려면 이 셈법을 지킵니다.
- 계획 예시 가격 2,990/3,010(WETH): 133 기록에는 없음. 133은 USD/HKD, 체결가 7.80 = 기존 호가 가격(매도 한도 7.79). 중간가가 아닙니다.
- 기관 133 fills 10건: 매수 5, 매도 5, 크기 3,000~20,000 test USD (evidence.md:241).
- 문서 불일치: docs/demo-day/appendix/tech.md:72는 "지속 주문장은 AES-GCM으로 저장"이라며 api.py:96-114를 인용하지만, 그 경로(shared_book.py)는 평문 저장입니다. AES-GCM은 book.py(전용 서비스)와 옛 예약 주문 영수증(preorders.py:93-109)뿐입니다. pitch-prep.md:224·308은 맞게 적혀 있습니다.
- README.md:367 "No mainnet deployment": 기관 쪽은 맞지만, 리테일은 이후 메인넷 배포가 있어 문장이 오래됐습니다.
