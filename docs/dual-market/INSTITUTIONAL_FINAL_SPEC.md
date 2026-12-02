# 기관 주문과 자금 확보 계획

기관 전용 서버는 사전에 등록된 서명 주문과 기관별 모의 보유자산을 사용한다. 주문은 정산 계정, 거래 단위, 만료, 양방향 상대 허용 목록, 수수료, 최소 보유량과 부분 체결 권한을 포함한다. 지원 자산은 WHSK, WETH, WBTC이며 수량은 기관 약정 lot, 현금은 micro-USDT 단위다. 서명된 가격 한도 대비 개선을 명시적으로 선택해야 한다. 개선액은 외부 시장 대비 절감액과 구분한다.

각 주문에 대해 가격순 최대 8개의 유효 후보 중 최대 4개 서로 다른 기관을 조합한다. 개인 엔진과 같은 가격·수수료 계산을 거쳐 보유자산과 최소 잔고를 확인한다. 미리보기에 포함된 해시 및 만료가 유효해야 모의 원장에 정산된다. 목표 조회는 별도 저장점에서 등록된 매도 주문과 잔액을 순차 투영하고 부족액을 반환한다. 목표 탐색은 유입액 우선 휴리스틱이며 정산 시간을 보장하지 않는다.

**Institutional**의 **Trading pair**에서 HSK/USD, BTC/USD, BTC/HKD, ETH/USD, ETH/HKD를 고른다. 거래쌍의 왼쪽은 매매 자산, 오른쪽은 가격과 결제에 쓰는 통화다. 매수·매도 방향을 바꿔도 거래쌍을 유지한다. **Previous markets**에서는 기존 거래쌍과 주문을 조회할 수 있다. 이 거래쌍의 수량 간격은 WHSK 1, WETH 0.0001, WBTC 0.00001, USD 1이다. 기관 계정으로 연결하면 기존 주문의 전용 원장 정산과 자금 확보 계획을 진행할 수 있다. Local EVM 인도는 테스트 토큰을 사용한다. 승인된 HSK Testnet 검증은 CLI에서 실행된다.

## 로컬 공용 지정가 주문장

**Place order**에서 같은 로컬 거래쌍의 매수·매도 주문을 가격과 접수 순서로 매칭한다. 매수 상한가가 매도 하한가 이상이면 먼저 접수된 주문의 가격으로 체결한다. 예를 들어 22,000 HKD에 대기 중인 1 WETH 매도에 같은 가격의 0.8 WETH 매수가 들어오면, 양쪽 주문에 0.8 WETH 체결이 기록되고 매도 잔량 0.2 WETH는 호가로 남는다. **Order book**을 열면 가격별 총수량을 볼 수 있다. 각 주문의 체결과 취소는 그 주문의 영수증 키로 확인한다. 체결은 로컬 원장에 기록된다. 이전 방식에서 이미 종료된 주문은 이력에 유지되며, 유효한 대기 주문은 공용 주문장으로 옮긴다.

## HashKey Exchange 현물 견적

기관 화면은 **HSK/USD**를 기본으로 연다. 로컬 주문창은 HSK·BTC·ETH 거래쌍에 아래의 공식 거래 단위를 적용한다. 읽기 전용 배포의 **Get quote**는 HashKey Exchange 홍콩의 공개 호가를 매수 시 낮은 매도호가부터, 매도 시 높은 매수호가부터 합산한다. 견적은 거래소 수수료 차감 전이다. [HashKey HK API](https://docs.hashkey.com/hk/en/index.html) · [HSK 상장 공지](https://support.hashkey.com/hc/en-gb/articles/55041028845337-New-Listing-on-HashKey-Exchange-HashKey-Platform-Token-HSK)

## HashKey Exchange 홍콩 현물 거래 단위

아래는 2026년 12월 2일 공개 거래쌍 API에서 거래 가능 상태와 법인 거래 허용을 확인한 대표 거래쌍이다. 수량 간격은 `LOT_SIZE.stepSize`, 가격 간격은 `PRICE_FILTER.tickSize`, 최소 주문 금액은 `MIN_NOTIONAL.minNotional` 기준이다. [공개 거래쌍 데이터](https://api-pro.hashkey.com/api/v1/exchangeInfo) · [필드 정의](https://docs.hashkey.com/#get-exchange-information)

| 종목 | 수량 간격 | 가격 간격 | 최소 주문 금액 |
|---|---:|---:|---:|
| HSK/USD | 0.01 HSK | 0.00001 USD | 10 USD |
| BTC/USD | 0.00001 BTC | 0.01 USD | 10 USD |
| BTC/HKD | 0.00001 BTC | 1 HKD | 80 HKD |
| ETH/USD | 0.0001 ETH | 0.01 USD | 10 USD |
| ETH/HKD | 0.0001 ETH | 0.01 HKD | 80 HKD |
| USDT/USD | 0.00001 USDT | 0.0001 USD | 10 USD |
| USDT/HKD | 0.001 USDT | 0.001 HKD | 80 HKD |

HSK/USD는 전문투자자 대상이며 최소 주문 수량은 50 HSK다. 수량과 주문 금액 조건을 모두 적용한다. USD는 미국 달러, HKD는 홍콩 달러, USDT는 달러 연동 토큰이다. [HSK 상장 공지](https://support.hashkey.com/hc/en-gb/articles/55041028845337-New-Listing-on-HashKey-Exchange-HashKey-Platform-Token-HSK) · [공개 거래쌍 데이터](https://api-pro.hashkey.com/api/v1/exchangeInfo)

USD/HKD 환전은 법정화폐 FX 서비스이며 주문당 최소 매도 금액은 100 USD 상당이다. 기관이 사용하는 Brokerage와 OTC 서비스는 거래쌍 및 거래 한도를 각각 안내한다. [FX 가이드](https://support.hashkey.com/hc/en-gb/articles/28055228782361-HashKey-Exchange-Foreign-Exchange-Guidelines) · [Brokerage 거래쌍](https://support.hashkey.com/hc/en-gb/articles/24648995538585-HashKey-Brokerage-Trading-pairs) · [OTC Marketplace 가이드](https://support.hashkey.com/hc/en-gb/articles/38681615024025-How-to-Use-Marketplace)

HSKChain의 WHSK, WETH, WBTC는 별도 온체인 토큰이다. 로컬 기관 주문장은 이 래핑 토큰과 USD/HKD 모의 통화 쌍을 사용한다. [HSKChain 토큰 목록](https://docs.hskchain.net/docs/Build-on-HashKey-Chain/Token-Contracts)

## HSKChain 온체인 단위

HSKChain 메인넷(체인 ID 177)의 30,912,342번 블록에서 확인한 토큰의 소수 자릿수는 WHSK·WETH 18자리, WBTC 8자리, USDT·USDC 6자리다. 이 값은 토큰의 최소 표시 단위다. [HSKChain 토큰 계약](https://docs.hskchain.net/docs/Build-on-HashKey-Chain/Token-Contracts)

같은 블록에서 유동성이 확인된 HSKSwap 풀의 예는 WHSK/USDT, WETH/USDT, WBTC/USDT, WHSK/USDC다. 여기서 가격 단위는 오른쪽에 적힌 USDT 또는 USDC 토큰이다. [WHSK/USDT](https://hsk.blockscout.com/address/0x4ff515761864e7838B0AdB8b5b2B8B7A068905dC) · [WETH/USDT](https://hsk.blockscout.com/address/0xb92b79ed6b370D5cFee2E14B1D0983C258304C16) · [WBTC/USDT](https://hsk.blockscout.com/address/0xd9EA2cE468957Ba49cCC38C4758Ed6ecD561449A) · [WHSK/USDC](https://hsk.blockscout.com/address/0xB580D654cE892181937Aac80EA165950CB7D0E02)
