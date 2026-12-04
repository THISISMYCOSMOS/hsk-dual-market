# 피치덱 숫자·주장 출처와 검증 환경

12/4 작성, 같은 날 12분 구조에 맞춰 장 번호를 고쳤고, 2차 수정에서 본편 14장(메인넷 증거를 7장으로 올리고 기관 두 장을 8장 한 장으로 합침) + 부록 3장으로 다시 맞췄습니다. 기관 문제 장을 2장에 합치고, 한계·고도화를 12장 리스크와 대응으로, 구현 계획·제안을 14장 결론으로 합친 뒤 번호를 다시 맞췄습니다. `pitch-plan.md`(팀 기획안)의 주장을 세 갈래로 교차검증했습니다: 개인 코드·기록, 기관 코드·기록, HashKey 공개 자료. 주장마다 서로 독립적인 출처 두 개를 찾았고, 하나뿐이면 그렇게 적었습니다.

환경 표기: **메인넷**(체인 177 실제 tx), **메인넷 읽기**(견적만 읽음), **포크**(메인넷 포크 로컬 실행), **테스트넷 133**, **로컬**(로컬 앱·모의 원장), **가상**(설명용 수치), **향후**(구현 안 됨).

## 기획안에서 바꾼 것

| 기획안 | 검증 결과 | 덱에서 |
|---|---|---|
| DEX 경로도 세 방식 중 하나로 실행 | DEX만 쓰는 계획은 실행하지 않음(settlement.py:82, Settlement.sol:134) | "실행하지 않고 HSKSwap 견적만 보여 줌", 점선 |
| Hybrid 실증 | 메인넷 포크에서만 실행(retail-authorized-fork.json). 133에서는 비경제적이라 거절 | Hybrid 카드에 "포크에서만" |
| 중간가격을 '탐색' | 가격은 양쪽 순개선을 같게 하는 규칙(bounds.py allocate, test_optimizer.py:92-123). 탐색은 상대·수량 조합(최대 7건, 128조합) | "규칙", 조합은 "탐색" |
| 80/80.5/81 가상 예시 | 메인넷 실측 39,480 / 39,600 / 39,720이 있음 | 실측으로 교체 |
| 수수료 최적화 | 수수료 = 운영 가스 + 최소 이익(기본 0). 요율 없음. 서명 상한 maxFeeAmount를 FeeLimit으로 강제 | "운영 가스만 회수, 요율 미정" |
| 손익분기 약 80 WHSK | 80은 백엔드가 받아 주는 최소 크기(첫 가스 추정 때문). 경제적 손익분기 추정은 약 65 WHSK | 65(추정)와 80(최소 크기) 구분 |
| 1차 실패 원인: 견적 블록 지연 | 기록은 QUOTE_WINDOW_EXPIRED 20회. 2차는 허용 지연 8블록, 견적 창 8초 | 부록 1 |
| 7일 수치·72개 지갑 4,949달러 | 7일 수치는 저장소에 있으나 사전 등록 아님. 72개 지갑·4,949달러는 저장소에 근거 없음 | 옛 12장(지금 11장 질문 대비)은 10개월 사전 등록 결과만, 7일은 부록 3에 '사전 등록 아님'으로, 72개 지갑은 뺌 |
| 기관 암호화 저장·RBAC | 기관 전용 서비스(모의 원장)에 구현·테스트됨. 133 정산 경로(앱 주문장)는 평문 | "구현 · 모의 원장", 연결은 향후 |
| 기관 중간가격 | 전용 서비스에서 한도 사이 잉여를 똑같이 나눔. 133 정산은 먼저 들어온 호가 가격(7.80) | 8장 가상 가격선 + 각주 |
| WETH/USDT 기관 거래 | 모의 원장에만. 133은 USD/HKD 테스트 토큰 | "가상 시나리오" |
| 재무 최적화 | 목표 금액·기한 → 등록한 매도 주문으로 모의 체결 후 FEASIBLE/SHORTFALL. 보유 하한 1개. 상환·RWA·지급 없음 | 8장 한 줄(모의 원장), 상환은 12장 고도화의 향후 |
| GF Token USD = 펀드 | GF Securities(HK)의 토큰화 증권(펀드 아님), 전문투자자 대상, 일 단위 상환 | "토큰화 증권" |
| HSKSwap 공식 DEX | 공식 문서에 HSKSwap 페이지 없음. 컨트랙트는 Uniswap V3 호환 | "공식" 표현 안 씀 |
| HIP→HTP→HSP 흐름 | 세 이름은 확인. 순서는 자료마다 다르고 HSP의 P를 Platform/Protocol로 다르게 씀 | 화살표 없이 나란히 |
| 팀원 역할 | 정보 없음 | 이름만 |

## 숫자별 출처

| 장 | 값 | 환경 | 출처 1 | 출처 2 |
|---|---|---|---|---|
| 2 | 0.64%(0.514 USDT), 0.98%, 4.44% | 메인넷 읽기 | reports/dual-market/mainnet-177-price-impact-20261203.json | docs/demo-day/pitch-prep.md:97-99, 리허설 문서의 0.641% 재측정 |
| 2 | 견적 블록 30,942,140 / 30,942,145 | 메인넷 읽기 | 같은 JSON | figure-brief.md:22 |
| 2 | 풀 수수료 0.30% | 메인넷 | contracts/src/Market.sol `POOL_FEE = 3000` | figure-brief.md:18 |
| 5 | 39,480 / 39,600 / 39,720 μUSDT, 각 +120 | 메인넷 | tx 0x908cfb25e08486ff1a763aa0dd5f25e1007cf25834d205ef233d2dbe2f8a03f3 OrderFilled 이벤트 | mainnet-settlement-preregistration.md 2차 실행 절 |
| 5 | 블록 30,985,843, 0.5 WHSK, 수수료 0, 가스 0.3178 HSK ≈ 0.025 USDT | 메인넷 | Blockscout tx | 같은 문서 |
| 6, 13 | 개인 정산 22건, 위반 거부 4건 | 테스트넷 133 | reports/dual-market 133 trade-01..20 + 2건(직접 셈) | README.md:27-31 |
| 7 | 메인넷 거부 2건(QuoteChanged 블록 30,987,306, NoTrade 30,987,291) | 메인넷 | reports/dual-market/mainnet-refusal-records-live-20261204.json | Blockscout tx 0x2d26…51e2, 0x802e…87d8 |
| 8 | AES-256-GCM, trader/viewer | 로컬(모의 원장) | backend/app/institutional/book.py:61-115, service.py:120-180 | backend/tests/test_institution_service.py:39-99 |
| 8 | 2,990 / 3,000 / 3,010 | 가상(규칙은 로컬에서 실행 확인) | bounds.py allocate | 1 WETH 실행 결과 3,000.000000 USDT |
| 8 | 133 기관 체결 7.80 HKD, 10,000 test USD | 테스트넷 133 | reports/dual-market/institution-book-133.json | reports/optimarket-demo-133/Timeline.md 1:12 |
| 8, 13 | 기관 정산 12건, 위반 거부 5건 | 테스트넷 133 | fill-01..10 + book-133 1 + 이전 배포 1(직접 셈) | README.md:27-31. 거부 시험 안 성공 tx 1건 추가로 체인상 13건 |
| 8 | 검사 항목 | 테스트넷 133 | InstitutionalSettlement.sol:100-121 | InstitutionalSettlement.t.sol:102-257 |
| 10 | 영상 100.1초, 장면 순서 | 로컬·테스트넷 133 | reports/optimarket-demo-133/Timeline.md | capture/timeline.json |
| 5, 12 | 100 WHSK +8,259/+8,260, 수수료 31,373, 운영자 +0.0044 | 포크 | mainnet-settlement-rehearsal.md 크기별 결과 표 | OrderFilled benchmarkUSDT와 잔액 변화로 재확인(같은 문서) |
| 5, 12 | 1,000 WHSK 각 +237,029, 수수료 31,813, 운영자 +0.0035 | 포크 | 같은 표 | 같은 문서 |
| 11 | 0.5 WHSK 운영자 −0.025 | 메인넷 | tx 가스 0.3178 HSK | 같은 표 0.5행(포크 −0.0253) |
| 11 | 손익분기 약 65 WHSK / 최소 크기 80 | 포크 | mainnet-settlement-rehearsal.md:141 | 출처 하나(추정) |
| 11 | 666 WHSK, 0.41 USDT, 90일 ≤ 0 | 메인넷 기록 | docs/demo-day/matching-frequency-preregistration.md 결과 절 | 사전 등록 커밋이 결과 커밋보다 먼저(git log) |
| 부록 3 | 668건 중 643건(96.3%), 99.6% | 메인넷 기록, 사전 등록 아님 | reports/dual-market/matching-frequency-7d-local-not-preregistered-20261204.json | — |
| 부록 1 | 테스트 516개(pytest 407, Solidity 54, Playwright 45, 포크 10) | 로컬 | pytest --collect-only, forge, playwright --list로 개수 확인 | docs/demo-day/test-run-20261204.md(실패 0의 유일한 근거) |
| 9 | 서명·전송 거부 29건(18종), 허용 10건, 도구 11개 | 로컬 | backend/tests 코파일럿 테스트 | pitch-prep.md |

## 공개 자료 (HashKey 생태계)

| 주장 | 출처 1 | 출처 2 |
|---|---|---|
| HIP(발행)·HTP(거래)·HSP(결제·정산) | HashKey 2026 중간 실적, HKEX 공시 2026-08-27 https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0827/2026082700250.pdf | CoinPost 인터뷰 2026-07-21 https://coinpost.jp/crypto/interview/hashkey-onchain-finance-japan/ |
| HashKey Exchange OTC Marketplace(기관 블록 거래·결제) | FY2025 실적, HKEX 공시 2026-03-27 https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0327/2026032701352.pdf | Blockchain Reporter 2025-09-05 |
| GF Token: GF Securities(HK) 토큰화 증권, 전문투자자, 일 단위 상환 | PR Newswire 2025-06-27 | Ledger Insights 2025-06-27 |
| CPIC Estable MMF: 토큰화 USD MMF, 전문투자자 | PR Newswire 2025-03-23 | CoinDesk 2025-03-24 |
| WHSK·WETH·USDT 공식 주소(체인 177) | https://docs.hskchain.net/docs/Build-on-HashKey-Chain/Token-Contracts | 공식 RPC에서 name()/symbol() 확인 |
| HSKSwap(Uniswap V3 호환) | 해커톤 안내 "DEXs such as HSKSwap" | 체인에서 router·quoter의 factory(), WETH9() 확인 |
| 주최 측이 HTP/RFQ API를 주지 않았다 | 확인 불가 | 우리 주장으로만 말함 |

## 저장소 문서와 코드가 어긋난 곳 (발표 전 정리 권장)

- docs/demo-day/appendix/tech.md:72: "지속 주문장은 AES-GCM 저장"이라 했지만 그 경로(shared_book.py)는 평문입니다.
- README.md:367 "No mainnet deployment": 개인 컨트랙트는 그 뒤 메인넷에 배포했습니다.
- docs/dual-market/EXECUTION.md의 "3% 수수료"는 옛 설명입니다.
- docs/demo-day/faq-v2.md:497: 7일 수치가 저장소에 없다고 했지만 있습니다.
- 서명된 allowFallback 플래그는 컨트랙트에서 아무 일도 하지 않습니다.

## 12분 구조에서 새로 쓴 숫자

| 장 | 값 | 환경 | 출처 1 | 출처 2 |
|---|---|---|---|---|
| 2 | 1,000 WHSK 차이 0.514 USDT | 메인넷 읽기 | reports/dual-market/mainnet-177-price-impact-20261203.json | pitch-prep.md:97 |
| 2 | 100,000 WHSK 4.44%를 기관 문제 근거로 | 메인넷 읽기 | 같은 JSON | 막대 그래프와 같은 값 |
| 11 | 견적 네 번 계산, 633,639 gas | 메인넷 | roadmap.md:177 | faq-v2.md:129-131 |
| 9, 부록 2 | 133 정산 34건에 모델 호출 없음 | 테스트넷 133 | faq-v2.md:347 | pitch-prep.md:176 |
| 13 | 파일럿 잴 숫자 4개 | 향후 | roadmap.md 2-5 | matching-frequency-preregistration.md:90 |
| 10 | 영상 장면별 환경 | 로컬·테스트넷 133 | reports/optimarket-demo-133/Timeline.md 표의 Environment 열 | capture/timeline.json |

## Fable 3차 검토 뒤 새로 쓴 사실

| 장 | 값 | 환경 | 출처 1 | 출처 2 |
|---|---|---|---|---|
| 7 | 배포 코드 해시 `0x20a7dea0…dc1c63`, `matchesBuild: true`, `codeHashPinned: true` | 메인넷 | reports/dual-market/mainnet-settlement-live-20261204-attempt2.json:9-12 | docs/demo-day/mainnet-settlement-preregistration.md(배포 확인 절차) |
| 7 | NoTrade tx status 1, 로그 PlanResult(planId, 0) 1건, Transfer 0건, 개선 118·119 μUSDT | 메인넷 | MP:194, MP:197, MP:199 | slide-copy.md:399-425(같은 tx의 탐색기 로그 캡처) |
| 7 | NoTrade 서명자는 자금 없는 새 키라 잔고가 아니라 로그가 증거 | 메인넷 | MP:199 | slide-copy.md:411 |
| 6 | 주문 경로 네 곳: EIP-712 서명, 고정 견적과 eth_call, settleQuoted, QuoterV2(SwapRouter02는 혼합 정산·포크) | 코드 | docs/demo-day/appendix/tech.md:43-66 | contracts/src/QuotedRetailSettlement.sol:16-31 |
| 6, 부록 1 | `settle`을 직접 불러도 개선 검사는 남고, 백엔드는 언제나 `settleQuoted` | 코드 | tech.md T5(:266, SOL:80-81, QRS:16-31) | tech.md:352 |
| 부록 1 | 기준을 TWAP이 아니라 QuoterV2로 하는 이유 | 코드 | tech.md T7(:278, MKT:56-69) | backend/app/market_data/provider.py:136 |
| 8 | 자금 목표 상태값 FEASIBLE/SHORTFALL과 부족액 | 모의 원장 | backend/app/institutional/book.py:300 | backend/app/institutional/service.py:413 |

11장에서 "탐색기 소스 검증"이라는 말은 쓰지 않습니다. 저장소에서 그 근거 문서를 찾지 못했고, 대신 배포 코드 해시가 저장소 빌드와 같다는 기록으로 말합니다.

## 독립 검토 뒤 고친 표현

| 장 | 전 | 후 | 근거 |
|---|---|---|---|
| 11, 부록 3 | 10개월 맞출 수 있던 물량 666 WHSK | 봇 추정 주소(스왑 50건 이상)를 뺀 표본 B의 값이라고 명시. 봇 포함 표본 A: 5분 창 37,150 WHSK, 순 절감 −232.9 USDT | matching-frequency-preregistration.md:24-26, 62-82 |
| 9 | 서명·전송 요청 29/29 거부 | 권한 밖 요청 29/29 거부, 모델 앞 규칙 필터(MOCK 테스트) | backend/app/agent/guardrails.py, backend/tests/test_copilot_guardrails.py:12-23, 45-83 |
| 9 | 각주 tools.py:47 | copilot.py:14-26(도구 11개) | copilot.py:14-26 |
| 2 | 100,000 WHSK 4.44% | 100,000 WHSK(약 8천 USDT) 4.44%, 풀이 얇다 | mainnet-177-price-impact-20261203.json(매도 약 7,865, 매수 약 8,222 USDT) |
| 10 | 0:00~0:33 로컬 앱 · 메인넷 읽기 | 로컬 모의 엔진 · 풀만 메인넷 읽기 | Timeline.md:19-30 |
| 10 | 기관 정산 영수증 | 스크린샷 대신 영상 자체를 넣어 캡션을 없앰(영상 속 tx 0xfece…, 블록 36526290. 옛 캡션의 이전 tx 0xb67c…, 블록 36431008) | README.md:209-219 |
| 5, 12, 부록 3 | 운영 가스만 회수 | 가스 추정치만큼 받음(100 WHSK에서 수수료가 실제 비용보다 커 운영자 +0.0044) | mainnet-settlement-rehearsal.md:125-127 |
| 11 | 스왑의 약 5배 | 비교 대상(포크 HSKSwap 스왑 126,525 gas)을 12장 본문과 대본에 | faq-v2.md:129-131 |

## 리스크·결론 재구성 뒤 새로 쓴 사실

| 장 | 내용 | 환경 | 출처 | 비고 |
|---|---|---|---|---|
| 5 | 크기별 개선: 0.5 WHSK +120/+120 μUSDT(0.30%), 100 WHSK +8,259/+8,260 μUSDT(0.10%), 1,000 WHSK +0.237/+0.237 USDT(0.30%) | 0.5는 메인넷, 100·1,000은 포크 | docs/demo-day/mainnet-settlement-rehearsal.md:120-128 | 수수료 뒤, 컨트랙트가 정산 블록에서 다시 읽은 HSKSwap 견적 대비(OrderFilled benchmarkUSDT). 견적 절대값은 쓰지 않음 |
| 7 | 세 tx 모두 한 컨트랙트 0xeccf…7C08, 조건은 팀이 만듦 | 메인넷 | 그림 07(docs/demo-day/figures/07-settled-vs-refused.svg, 5d50b37) | refusal JSON과 대조됨 |
| 11 | 가스 약 5배의 비교 기준: 메인넷 정산 633,639 gas 대 포크 HSKSwap 스왑 126,525 gas | 메인넷 · 포크 | mainnet-settlement-rehearsal.md:154, faq-v2.md:129-131 | 크기·환경이 달라 "같은 규모"라고 말하지 않음 |
| 13 | 위반 정산 9건 모두 거부 = 개인 4 + 기관 5 | 테스트넷 133 | 6·8장 행과 같음 |
| 5 | 일부 매칭(1,000 대 600 WHSK, 600 직접 + 400 같은 tx 풀): 판매자 +154,998 μUSDT(0.19%), 구매자 +154,996 μUSDT(0.32%), 수수료 0 | 포크(블록 30,592,078) | reports/dual-market/retail-authorized-fork.json:174-193 | docs/demo-day/pitch-prep.md:133 |
| 7, 부록 1 | 거부 가스는 운영자 부담: QuoteChanged 129,417 gas(약 0.0051 USDT), NoTrade 420,400 gas(약 0.0166 USDT) | 메인넷 | reports/dual-market/mainnet-refusal-records-live-20261204.json:113-138, 237-249 | 같은 JSON의 cost.totalUSDTAtPool |
| 부록 1 | 30분 표본에서 스왑 있던 블록 900개 중 6개(0.67%), 6블록 지연이면 되돌림 약 4%(추정) | 메인넷 읽기 | 같은 JSON :36-44 | 1-(1-0.0067)^6 ≈ 3.9% |
| 부록 3 | 5분 안에 맞출 수 있던 물량은 봇 포함 거래량의 0.91%(37,150 WHSK, 상한) | 메인넷 기록 | docs/demo-day/matching-frequency-preregistration.md:62-82 | 표본 A |


## 2차 수정(영상 내장 · 순서 변경) 뒤 새로 쓴 사실

| 장 | 숫자·주장 | 환경 | 원천 | 교차 확인 |
|---|---|---|---|---|
| 10 | 데모 영상 파일 내장(1920×1080 h264, 100.1초, 2,989,259바이트), 포스터 0:12 장면 | 로컬·테스트넷 133 | reports/optimarket-demo-133/OptiMarket-Demo-133.mp4, docs/media/demo-video-poster.jpg | pptx 안 ppt/media/media1.mp4, slide10.xml의 a:videoFile · p14:media 링크 |
| 10 | 장면 띠 7구간, 환경 띠 4구간(0:00 · 0:33 · 1:03 · 1:17) | 로컬·테스트넷 133 | reports/optimarket-demo-133/Timeline.md | 영상 길이 비례로 그림 |
| 11 | 지금: 백엔드는 80 WHSK 이상만 받음, 손익분기는 포크 추정 약 65 WHSK | 코드 · 포크 | mainnet-settlement-rehearsal.md:141 | 백엔드 최소 크기 80 |
| 부록 1 | 메인넷 30분 표본에서 스왑이 있는 블록은 드묾(900 중 6, 0.67%) → 되돌림도 드물 것으로 추정 | 메인넷 기록 | reports/dual-market/mainnet-refusal-records-live-20261204.json:36-44 | 숫자는 노트 질문 대비에만 |
| 부록 1 | 운영자는 거절은 해도 한도 · 최소 개선 · 수수료 상한을 넘겨 받을 수 없음, settle 직접 호출도 개선 검사 남음 | 코드 | docs/demo-day/appendix/tech.md T5(:262-266) | SOL:134-135, 157-160 |
| 부록 2 | 로컬 모델 Ollama, TRADE_MODEL qwen3:1.7b, CHAT_MODEL qwen2.5:3b | 로컬 | backend/app/agent/orchestrator.py:25-26 | 화면은 "Ollama · Qwen 계열" |
| 3 | 두 엔진의 입구는 대화형 AI 에이전트(Track 1) | 로컬 | backend/app/agent/orchestrator.py | 9장과 같은 서술 |
