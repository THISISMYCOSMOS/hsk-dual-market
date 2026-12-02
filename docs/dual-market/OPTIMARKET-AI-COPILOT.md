# OptiMarket AI Copilot

## 실행

개인·기관 거래 화면의 기존 대화창에 Copilot을 연결했다. 개인 채팅은 로컬 Ollama의 Qwen3를 사용한다. 기관 Account 채팅은 인증된 기관 백엔드에서 승인된 읽기 도구를 실행한다. 풀 정보는 기본 접힘으로 유지하며, 화면이 보이는 동안 15초마다 갱신한다. 대화 메뉴에 기록 조회·삭제, 다시 생성, 시장 데이터 새로고침, 접기·확장을 배치했다.

~~~sh
ollama pull qwen3:1.7b
LLM_PROVIDER=ollama make dev-fork
~~~

| 설정 | 용도 |
|---|---|
| LLM_PROVIDER, LLM_MODEL | Copilot 기본값은 Ollama의 qwen3:1.7b. 모델 선택은 기존 HSK_TRADE_MODEL 설정을 따름 |
| HSK_OLLAMA_URL, LLM_BASE_URL | 로컬 Ollama 루프백 URL. 기본값 http://127.0.0.1:11434 |
| HSK_MAINNET_RPC_URL, HSK_MAINNET_RPC | 메인넷 읽기 RPC. 기본값 https://mainnet.hsk.xyz |
| MARKET_DATA_MODE | MAINNET 기본. MAINNET, LIVE, READ_ONLY, MAINNET_READ_ONLY에서 Copilot 메인넷 도구 사용 |
| MARKET_CACHE_TTL_SECONDS, RPC_TIMEOUT_SECONDS | 풀·견적 캐시 5초, RPC 유효 시간 3초 기본. 스왑 집계의 결과 캐시는 45초 |
| HSK_NETWORK, HSK_ACTION_MODE, HSK_EXECUTION_MODE | 기존 실행 환경 설정. 데모 주문은 로컬 Anvil 포크 또는 모의 원장 사용 |
| HSK_RISK_MIN_SWAPS_24H, HSK_RISK_MAX_INACTIVITY_SECONDS, HSK_RISK_MAX_PRICE_IMPACT_PCT, HSK_RISK_MAX_EXTERNAL_GAP_PCT | 거래 활동, 정체 시간, 가격충격 및 가격 괴리의 관측 기준 |

메인넷 읽기에서 RPC 체인 ID 177과 HSKSwap 풀의 Factory 등록을 확인한다. Quoter 견적·풀 상태·스왑 집계는 검증 가능한 블록에 묶는다. 실행 경로 비교는 현재 주문을 실행하는 포크의 주문장과 견적을 사용하며 결과에 FORK 또는 MOCK을 붙인다. [HashKey Chain 네트워크](https://docs.hskchain.net/docs/Build-on-HashKey-Chain/network-info) · [공식 토큰 주소](https://docs.hskchain.net/docs/Build-on-HashKey-Chain/Token-Contracts)

## 도구와 금융 수치

| 도구 | 데이터와 계산 |
|---|---|
| get_pool_state | 계약의 토큰 순서, decimals, 풀 잔액, 수수료, 활성 유동성 및 sqrtPriceX96에서 환산한 현물 비율 |
| get_pool_activity | 1시간·24시간·7일 구간의 실제 Swap 로그. 블록 타임스탬프 경계, 토큰 부호, 거래 해시·로그 인덱스 중복 제거 및 USDT 레그로 계산 |
| get_price_impact | 동일 블록의 HSKSwap Quoter 매수·매도 견적과 평균가. 수수료 포함 괴리와 수수료 제외 추정 가격충격을 구분 |
| get_pool_twap | 풀 observe 기록에서 계산한 5분·30분·1시간·24시간 가중 가격. 관측 기록이 부족하면 조회 불가 |
| get_market_price_gap | HashKey Global HSK/USDT의 거래 중임이 확인된 호가와 검증된 WHSK 래핑 계약을 근거로 비교 |
| analyze_pool_risk | 거래 빈도, 마지막 거래, 수량별 가격충격 및 외부 괴리를 설정한 수치 기준과 비교 |
| compare_execution_routes | 서명용 주문창의 조건과 등록된 상대 주문으로 DEX·직접·혼합 후보를 읽기 전용 평가. DEX 기준가와 실제 선택 가능한 후보를 구분 |
| read_order, read_wallet, prepare_order | 자신의 확인된 주문·정산 내역과 지갑을 조회하거나 명시된 주문 조건을 초안으로 변환 |

활성 유동성은 풀 내부 단위 L이다. 거래대금 비율은 해당 풀의 관측값이다. 가스 비용은 Quoter의 예상 가스량과 알려진 가스 가격으로 산출한 L2 추정치이며, L1 비용·승인·별도 정산 비용은 포함되지 않는다. 외부 호가 비교는 거래 비용과 체결 가능성까지 평가하는 차익거래 계산이 아니다. [HashKey Global API](https://docs.hashkey.com/glb/en/index.html) · [WHSK 검증 계약](https://hsk.blockscout.com/address/0xb210d2120d57b758ee163cffb43e73728c471cf1?tab=contract)

## 스트리밍과 권한

- POST /agent/chat/stream은 NDJSON으로 시작, 도구 시작·완료, 구조화 결과, 출처, 답변 조각, 완료·오류를 보낸다. 브라우저의 Stop은 스트림을 취소하고 가능한 대기 작업을 중단한다. 이미 시작된 동기 RPC는 설정한 조회 제한 시간까지 진행될 수 있다.
- 네이티브 Ollama 스트림의 도구 인자는 모두 받은 뒤 확인하며, 실제 도구는 사용자가 제시한 조건과 기존 양식에 묶인 인자만 받는다. 모델은 허용된 관측 설명을 고르고 서버는 실제 도구 결과의 수치만 보여준다. 내부 추론은 브라우저로 전달하지 않는다. [Ollama 스트리밍](https://docs.ollama.com/capabilities/streaming) · [Ollama 도구 호출](https://docs.ollama.com/capabilities/tool-calling)
- 대화 기록은 API 프로세스 메모리에 보관하며 최대 24시간으로 제한한다. 개인은 같은 출처의 HttpOnly 브라우저 세션, 기관 Account는 인증 자격과 시장 유형에 묶는다. 다른 출처·프로세스에서 기록을 공유하려면 별도의 영속 저장소와 세션 구성이 필요하다.
- 개인의 서명된 새 주문은 등록한 브라우저에서 조회할 수 있다. 기존 주문은 일회용 지갑 메시지 서명으로 소유자를 확인한다. 서명된 등록 요청을 다른 세션에서 재전송해도 상대 주문을 읽을 수 없다. 기관 Account는 본인 주문과 집계된 본인 정산값만 반환한다. 기관 질문 원문과 주문 조건을 모델에 전송하지 않는다.
- Apply to order는 양식만 고친다. 주문 등록과 체결은 기존 서명 및 실행 흐름에서 처리하며, Copilot 도구에는 거래 등록, 송신, 체결 권한이 없다.

## 변경 파일

- 백엔드 스트림 및 권한: backend/app/agent/copilot*.py, orchestrator.py, backend/app/api/main.py
- 온체인 데이터 및 비교: backend/app/market_data/{provider,swaps,exchange}.py, backend/app/api/route_preview.py, backend/app/orderbook/store.py
- 기관: backend/app/institutional/service.py
- 화면: frontend/src/{OrderChat,CopilotContent,AssistantMarkdown,DualMarket,InstitutionalTrading}.tsx, frontend/src/copilot.ts, frontend/src/order-assistant.css
- 검증: backend/tests/test_{retail_copilot,copilot_market,institution_copilot}.py 및 채팅·기관 브라우저 회귀

## 실제 검증

2026-12-02 KST, 로컬 화면 http://127.0.0.1:5198/ 에서 검증했다. 로컬 주문의 RPC는 http://127.0.0.1:8762 이고 체인 ID는 31337이다.

| 시나리오 | 실제 응답과 관측 |
|---|---|
| 현재 풀 | Qwen3가 get_pool_state, get_pool_activity, get_price_impact를 선택했다. 메인넷 블록 30933554 에서 0.08040899351 USDT/WHSK와 풀 수수료 0.3%를 확인했다 |
| 24시간 스왑 | Qwen3가 get_pool_activity를 선택했다. 28건 중 매수 거래대금 246.296858 USDT, 매도 거래대금 118.341511 USDT였다. 직전 검증 관측을 CACHED로 표시했다 |
| 수량별 견적 | Qwen3가 get_price_impact를 선택했다. 블록 30933560 의 Quoter가 1,000 WHSK에 80.152412 USDT, 10,000 WHSK에 800.144868 USDT를 반환했다. 수수료 제외 추정 가격충격은 0.019153%, 0.191199%였다 |
| 최적 경로와 후속 질문 | 로컬 포크의 블록 30592079 에서 DEX 기준 수령 추정 80.557936 USDT와 직접·혼합 후보의 실행 불가를 확인했다. 이어진 DEX 제외 요청은 같은 1,000 WHSK와 기존 조건에서 DEX를 껐다 |
| 주문 초안 | 1,000 WHSK, 최소 0.08 USDT, SELL의 초안을 추출했다. 채팅 전후 주문 및 체결 레코드 수가 동일했다. 실제 브라우저에서도 732 WHSK, 0.075 USDT 초안을 양식에 반영하는 동안 주문 등록 요청이 발생하지 않았다 |
| 기관 인증 | 기관 전용 API의 미인증 조회는 401이었다. 인증된 실 데모 세션은 자신의 모의 주문 OPEN 사유를 반환했다. 별도의 서명된 기관 검증 주문에서 PENDING 원인과 타 계정·타 자격 접근 차단도 확인했다 |
| 조회 장애 | 메인넷 읽기에 실제 로컬 RPC 체인 31337을 지정하자 NOT_AVAILABLE과 빈 금융 수치가 반환됐다. 시장 캐시의 STALE, PARTIAL 표시는 회귀에서 확인했다 |
| UI와 스트림 | 기존 패널에서 실시간 도구 진행, Stop, 맥락 유지, 새 대화, 기록 전환과 링크를 검사했다. 프런트 빌드, 변경 범위 백엔드 테스트 119개와 Playwright 35개가 통과했다 |

성능 표본에서 첫 전체 분석은 13.97초, 같은 세션의 캐시된 24시간 집계는 1.75초, 두 매도 견적은 7.53초, 포크 경로 비교는 2.38초였다. 전체 분석에서 요청 시작 이벤트는 0.02초, 첫 도구 시작은 5.38초, 구조화 결과는 10.18초에 수신했다. 별도의 7일 전체 스왑 집계는 5.64초, 30분 TWAP도 실제 풀 오라클에서 조회했다.

최적 경로와 주문 초안의 위 표본에서는 Qwen3가 유효한 도구 호출을 반환하지 않아 서버가 사용자 조건으로 묶인 읽기 도구를 실행했다. 기록에는 이 경우 MODEL_SELECTED_NO_TOOLS와 서버 선택 상태를 남긴다. 기관 채팅은 별도 백엔드에서 결정론적으로 읽고 설명한다. 예상 절감액은 거래 시점 비용과 DEX 반사실의 실측이 있을 때만 실현값으로 구분한다. 이 작업에서 메인넷 계약 배포와 실자산 거래는 수행하지 않았다. [메인넷 관측 블록 30933554](https://hsk.blockscout.com/block/30933554) · [견적 블록 30933560](https://hsk.blockscout.com/block/30933560)
