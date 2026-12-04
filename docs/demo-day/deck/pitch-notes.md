# 피치덱 발표자 노트

`scripts/demo/build_pitch.py`가 `## <장 번호>` 절을 그 장의 발표자 노트로 넣습니다. 숫자의 출처와 환경은 `pitch-sources.md`에 모았습니다.
시간은 한국어 1초 4.5음절로 잰 계산값입니다(`check_pitch.py`가 출력). 대본 약 290초에 영상 100초를 더하면 약 6분 30초입니다. 5분에 맞추려면 4, 10, 7, 14, 9장을 이 순서로 빼면 됩니다(약 95초). 14장을 빼면 13장 끝에 "수요는 아직 증명하지 못했습니다" 한 문장을 붙입니다.

## 01

발표 (약 9초)
개인과 기관은 거래하는 목적이 다릅니다. 저희는 각자의 목적에 맞는 실행 계획을 계산하고, 조건은 체인에서 검사하는 HSK OptimalMarket을 만들었습니다.

환경: 없음(표지).

## 02

발표 (약 13초)
엔진은 둘입니다. 개인은 거래비용을 줄이는 엔진, 기관은 정보를 보호하고 금융 목적에 맞추는 엔진입니다. 컨트랙트도 따로 있고, 검사하는 조건이 다릅니다. 대화형 AI와 HashKey Chain은 함께 씁니다.

출처: contracts/src/QuotedRetailSettlement.sol, contracts/src/InstitutionalSettlement.sol, backend/app/agent/orchestrator.py

## 03

발표 (약 16초)
같은 시각에 누군가는 WHSK를 팔고 누군가는 삽니다. 지금은 둘 다 따로 풀을 거치고 둘 다 수수료를 냅니다. 메인넷 견적으로 보면 사는 값과 파는 값의 차이가 천 개에서 0.64%, 십만 개에서 4.44%입니다.

출처·환경: 메인넷 177 HSKSwap QuoterV2 읽기 전용. reports/dual-market/mainnet-177-price-impact-20261203.json. 견적 블록 30,942,140과 30,942,145(5블록 차). 퍼센트는 차이를 중간 견적으로 나눈 값입니다. 차이 전체가 절감액은 아닙니다.

## 04

발표 (약 15초)
그래서 체결 방식을 고릅니다. 반대 주문이 수량까지 맞으면 직접 교환합니다. 일부만 맞으면 겹치는 만큼 직접, 나머지는 HSKSwap으로 보냅니다. 둘 다 낫지 않으면 실행하지 않고 HSKSwap 견적만 보여 줍니다.

출처·환경: DEX만 쓰는 계획은 실행하지 않음(backend/app/execution/settlement.py:82, contracts/src/Settlement.sol:134). Direct는 메인넷 1건. Hybrid는 메인넷 포크에서만(reports/dual-market/retail-authorized-fork.json). 수량은 설명용 예시.
피할 말: "DEX로 보내 드립니다"(우리가 실행하지 않음), "Hybrid를 메인넷에서 검증"(포크만).

## 05

발표 (약 17초)
실제 메인넷 한 건입니다. 판매자가 HSKSwap에서 받을 값은 39,480, 구매자가 낼 값은 39,720이었습니다. 엔진은 두 사람의 순개선이 같아지게 나눕니다. 그래서 39,600에서 만났고, 둘 다 120씩 나아졌습니다.

출처·환경: 메인넷 tx 0x908cfb25…a03f3, 블록 30,985,843, 0.5 WHSK, 수수료 0. 가격 규칙 backend/app/economics/bounds.py(allocate), 테스트 backend/tests/test_optimizer.py:92-123. 탐색하는 것은 상대 주문과 수량 조합(최대 7건)이고, 가격은 규칙으로 정합니다. 120/39,480 = 0.304%, 120/39,720 = 0.302%.
피할 말: "가격을 AI가 찾는다"(규칙입니다).

## 06

발표 (약 16초)
계산은 엔진이 하지만 판단은 컨트랙트가 합니다. 정산 tx 안에서 HSKSwap 견적을 다시 읽고, 견적이 바뀌었으면 전부 되돌리고, 개선이 모자라면 체결하지 않습니다. 테스트넷에서 22건이 정산됐고 일부러 깬 4건은 모두 거부됐습니다.

출처·환경: QRS:25(QuoteChanged), SOL:135(NoTrade), SOL:152-156(FeeLimit), SOL:176-177. 테스트넷 133 개인 22건(trade-01..20 + 2), 거부 4건(QuoteChanged, InvalidSignature, InactiveOrder, FeeLimit). 메인넷: 체결 1, 거부 2(팀이 만든 조건). 이 보장은 직접·혼합 정산 경로의 것입니다.

## 07

발표 (약 15초)
기관은 다릅니다. HashKey는 이미 발행, 거래, 결제와 정산 인프라를 운영합니다. 기관에게 중요한 것은 주문 정보가 새지 않는 것, 그리고 허용 상대와 한도, 상품 조건을 지키는 것입니다.

출처: HashKey 2026 중간 실적 HKEX 공시(2026-08-27), FY2025 실적(2026-03-27, OTC Marketplace), PR Newswire(GF Token 2025-06-27, CPIC Estable MMF 2025-03-23). HSP의 P를 Platform/Protocol로 다르게 쓰는 자료가 있어 화살표 순서를 그리지 않았습니다.

## 08

발표 (약 18초)
그래서 원본 주문은 오프체인에 둡니다. 기관 전용 서비스는 주문과 잔액을 암호화해 저장하고, 기관마다 자기 주문만 보게 합니다. 체인에는 정산할 값만 올리고, 기관 컨트랙트가 위임 조건을 검사합니다. 서버가 복호화해서 계산하므로 FHE나 TEE는 아닙니다.

출처·환경: AES-256-GCM backend/app/institutional/book.py:61-115, 역할 service.py:120-180, 테스트 backend/tests/test_institution_service.py:94-99, :39-63. 기관 전용 서비스는 모의 원장 정산입니다. 테스트넷 133 정산은 앱 주문장 경로(shared_book.py)이고 평문 저장입니다. 두 경로 연결은 향후.
피할 말: "133 정산 주문도 암호화"(아님), "기밀 정산"(정산 값은 공개).

## 09

발표 (약 15초)
가상의 예입니다. A는 최소 2,990, B는 최대 3,010에 100 WETH를 거래하려 합니다. 엔진은 한도 사이 여유를 똑같이 나눠 3,000에 맞춥니다. 개인과 같은 원리지만 기준이 HSKSwap이 아니라 각자의 한도입니다.

출처·환경: 가상 주문. 규칙 bounds.py, book.py:181-223(상대 최대 4곳). 1 WETH로 실행해 3,000.000000 USDT 확인(모의 원장). WETH/USDT는 모의 원장에만 있음. 테스트넷 133 기관 정산은 USD/HKD 테스트 토큰이고 먼저 들어온 호가 가격(7.80)에 체결.

## 10

발표 (약 15초)
기관은 목적이 있는 거래를 합니다. 예를 들어 기한 안에 10만 USDT를 내야 한다면, 엔진은 기한, 보유 하한, 팔 권한, 비용을 보고 계획을 짭니다. 지금은 등록한 매도 주문으로 채울 수 있는지와 부족액까지 계산합니다. 토큰화 상품 상환은 다음 단계입니다.

출처·환경: 가상 보유액. 구현 범위 book.py:272-302(FEASIBLE/SHORTFALL, 최대 16단계 모의 체결), minimumRemainingLots, Funding 탭(InstitutionalTrading.tsx). GF Token 상환·RWA·실제 지급은 구현 안 함. GF Token은 토큰화 증권(펀드 아님), 전문투자자 대상.

## 11

발표 (약 14초)
기관 컨트랙트는 기관이 서명한 위임서만 봅니다. 서명, 단가 한도, 수량, 허용 상대, 만료입니다. 테스트넷에서 12건이 정산됐고, 조건을 깬 5건은 모두 거부됐습니다.

출처·환경: contracts/src/InstitutionalSettlement.sol:100-121, 테스트 InstitutionalSettlement.t.sol, MandateEnforcement.t.sol. 테스트넷 133 배포 0x52bE78f5…6e211D. 12건 = book-133 1 + fill-01..10 + 0xa388 배포 1(README 셈). 거부 5건 시험 안에 성공 tx 1건이 더 있어 체인상 성공 tx는 13건입니다. 메인넷 배포 없음.

## 12

발표 (영상 100초 + 말 약 6초)
실제 화면입니다. 화면마다 어느 환경인지 자막과 표시를 붙였습니다.
(영상 재생. 끝나면 미리 연 Blockscout 탭에서 메인넷 정산 tx를 보여 줍니다.)

출처·환경: reports/optimarket-demo-133/OptiMarket-Demo-133.mp4, Timeline.md. 로컬 앱은 메인넷 풀을 읽기만 합니다. 정산은 테스트넷 133, 팀 테스트 키, 운영 스크립트. 재무(Funding) 장면은 영상에 없습니다. 미리 열 탭: https://hsk.blockscout.com/tx/0x908cfb25e08486ff1a763aa0dd5f25e1007cf25834d205ef233d2dbe2f8a03f3

## 13

발표 (약 16초)
수수료는 개선분 안에서만 받습니다. 지금은 운영 가스만 회수하고 요율은 정하지 않았습니다. 포크에서 백 개는 수수료가 개선의 3분의 2였지만, 천 개에서는 6%였습니다. 크기가 커질수록 사용자 몫이 커집니다.

출처·환경: 0.5 WHSK 메인넷 실측, 100·1,000 WHSK 메인넷 포크(docs/demo-day/mainnet-settlement-rehearsal.md 크기별 결과 표). 손익분기 약 65 WHSK는 같은 문서의 추정, 80 WHSK는 백엔드가 받아 주는 최소 크기. 기관 이용료는 향후 검토안.

## 14

발표 (약 17초)
수요는 아직 증명하지 못했습니다. 분석 규칙을 먼저 정하고 10개월 기록을 봤더니, 5분 안에 맞출 수 있던 물량이 모두 합쳐 666 WHSK였고 최근 90일은 절감이 없었습니다. 그래서 실제 주문으로 재 보려고 합니다.

출처·환경: docs/demo-day/matching-frequency-preregistration.md(사전 등록 커밋이 결과 커밋보다 먼저). 386건은 주소당 50건 미만 기준의 추정. 666 중 591이 한 쌍. 7일 수치는 reports/dual-market/matching-frequency-7d-local-not-preregistered-20261204.json(사전 등록 아님). 계획안의 "7개월 72개 지갑, 4,949달러"는 저장소에 근거가 없어 뺐습니다.

## 15

발표 (약 14초)
저희는 HashKey 인프라를 대체하지 않습니다. 지금은 HSKSwap 견적과 유동성을 그대로 쓰고, 기관 인프라는 공식 권한을 얻은 뒤에 연결합니다. 직접 매칭은 LP 수수료를 줄일 수 있어서 LP 배분도 함께 설계하겠습니다.

출처: HSKSwap 라우터·견적기는 Uniswap V3 호환(체인에서 factory, WETH9 확인). 공식 문서에 HSKSwap 페이지는 없어 "공식 DEX"라고 쓰지 않습니다.

## 16

발표 (약 14초)
다음은 실제 주문입니다. HashKey 팀과 소규모 파일럿을 하고 싶습니다. 잴 숫자와 기준은 첫 주문 전에 공개하고, 결과는 그대로 공개하겠습니다. 그 다음이 공식 기관 인프라 연동입니다.

출처: docs/demo-day/appendix/roadmap.md

## 17

발표 (약 7초)
계산은 오프체인에서, 신뢰는 온체인에서. HSK OptimalMarket이었습니다. 감사합니다.

QR: 저장소 https://github.com/THISISMYCOSMOS/hsk-optimal-market, 메인넷 컨트랙트 https://hsk.blockscout.com/address/0xeccf705833986F223C1F2B3a58b28205bab37C08
팀원 역할은 아직 받지 못해 이름만 넣었습니다.
