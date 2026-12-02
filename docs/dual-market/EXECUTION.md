# 현재 실행 경로

개인 서비스는 서명 주문의 비용 상한, 수수료 상한, 최소 이득, 부분·자동 체결 권한을 검사한다. 공개 RPC 조회, Fork 실행, 승인된 운영자 CLI는 각각 별도 진입점을 쓴다. 비용 회수와 실제 영수증을 확인하고 로컬 주문의 실행 단계를 조회할 수 있다. [개인 검증](../../reports/retail_validation.json) · [백엔드 실행 추적](AGENT-CLI.md)

기관 전용 주문장은 인증된 기관별로 결과를 제공한다. 모의 원장과 별도로 승인 자산 EVM 패킷을 시뮬레이션할 수 있다. [기관 실행](INSTITUTIONAL_DEPLOYMENT.md)

## 이전 버전 실행 기록

아래 수치·정책·화면은 과거 버전의 검증 기록이다.

# 실행 및 검증 기록

## 개인 시장

기존 합의된 WHSK 고정 수량을 유지한다. 매도는 exact-in, 매수는 exact-out이다. 시장 스냅샷의 블록에 DEX 기준·각 직접 체결량·잔량 견적을 고정한다. 기존 주문을 바로 읽고 필요한 수량의 견적을 병렬로 수집한다. 조회 시간 예산은 1.5초다. 만료 시 누락된 기준을 0원 또는 절감액으로 간주하지 않는다. 사인된 전량 DEX fallback, 직접 전량 및 직접+잔량 DEX를 검사한다. 요청자가 허용한 지정가 주문에서만 부분 체결 후보를 생성한다. 기존 검색 상한은 반대 주문 7건과 조합 평가 128회다. 전역 최적해를 보장하지 않는다.

각 참여자의 비용 차감 후 순절감액은 최소 1 micro-USDT이면서 서명한 최소 절감액 이상이어야 한다. 승인 가격·수량·기한·비용 상한 및 정산 권한도 검사한다. 개인 주문은 탐색한 허용 후보에서 양측의 총순절감액이 가장 큰 경로와 가격을 택한다. 부분 체결에 서명한 경우 전량과 부분 후보도 비교한다. 총액이 같으면 요청자와 반대편 전체의 순절감액 차이가 작은 후보가 우선이다. 정산 가능한 최적화 후보가 없을 때만 명시적으로 승인된 속도 우선 즉시 주문의 전량 DEX fallback을 사용한다. 복수 상대 주문의 최소 절감액은 개별 검사한다.

단일 쌍의 서비스료는 각 가격에서 산정한다. 양쪽에 같은 금액을 부과하며, 1인당 수수료는 운영자의 확인된 직접비 절반, 양측 중 작은 수수료 차감 전 순이득의 3%, 각자의 승인 수수료·총비용·가격·최소 순이득 여유분 중 최솟값을 micro-USDT 단위로 내림한다. 이득 배분 비율에는 상한이 없다. 운영비가 확인되지 않았거나 수수료 승인이 없으면 서비스료는 0이다. 다자 주문과 전량 DEX fallback의 서비스료도 기존대로 0이다.

같은 경로·수량에서 직접 대금은 한쪽의 수입이자 다른 쪽의 지출이다. 서비스료 차감 전 양측 이득의 합은 가격에 따라 변하지 않는다. 엔진은 승인 범위 안에서 서비스료 차감 후 합계를 먼저 최대화하고, 동률인 정수 가격 구간에서 양측 순이득의 차이를 최소화한다. 따라서 수수료 징수가 승인됐어도 선택된 가격의 수수료는 0일 수 있다. DEX 호가에 포함된 스왑 수수료·가격 충격은 중복 공제하지 않는다. 운영자가 부담한 비용과 실제 수수료 수입은 별도로 대조한다.

#### 같은 주문의 정책 전후 비교

기준 리비전 `3da926f`와 현재 엔진에 동일한 주문·수량·합성 DEX 호가·비용 벡터를 입력했다. 매도자 1명이 1,000 WHSK를 전량 매도하고 매수자 B는 최소 순이득 0.50 USDT를 승인했다. 대안 매수자 C에는 승인 비용 0.10 USDT가 추가된다. 표의 금액 단위는 USDT다. 후보 수는 서명 조건을 만족한 직접 경로 수이며 미제출 행의 순절감액은 산출하지 않는다.

| 주문장과 정책 | 가능 후보 | 상대 | 매도자 순절감 | 매수자 순절감 | 합계 | 운영비 / 회수액 |
|---|---:|---|---:|---:|---:|---:|
| B만 · 이전 | 0 | — | — | — | — | 0 / 0 |
| B만 · 변경 | 1 | B | 0.148052 | 0.500000 | 0.648052 | 0.010000 / 0 |
| B와 C · 이전 | 1 | C | 0.269026 | 0.269026 | 0.538052 | 0.010000 / 0.010000 |
| B와 C · 변경 | 2 | B | 0.148052 | 0.500000 | 0.648052 | 0.010000 / 0 |
| C만 · 이전 | 1 | C | 0.269026 | 0.269026 | 0.538052 | 0.010000 / 0.010000 |
| C만 · 변경 | 1 | C | 0.000033 | 0.548019 | 0.548052 | 0.010000 / 0 |

마지막 행은 가격에 따라 서비스료가 달라지는 사례다. 작은 사전 이득 33 micro-USDT의 3%를 내림하면 0이다. 거래자 절감액의 증가분 중 수수료 감소분은 운영자의 회수액 감소와 대응한다. 운영비 0.01 USDT는 이 실험에 고정한 체결당 가정이다. 실제 운영 수익으로 집계하지 않는다. [비용 항목과 비교 원자료](../../reports/dual-market/retail-policy-comparison.json)

통합 체크아웃에서 재현한다. 두 실행 모두 같은 비교 스크립트를 사용한다.

```sh
baseline_dir=$(mktemp -d)
git archive 3da926f backend | tar -x -C "$baseline_dir"
PYTHONPATH="$baseline_dir" .runtime/venv/bin/python scripts/demo/compare_retail_policy.py
PYTHONPATH=. .runtime/venv/bin/python scripts/demo/compare_retail_policy.py
```

#### 고정 블록 포크에서 재검증

HSK 블록 30,592,078에서 분기한 로컬 Anvil에서 동일 주문(1,000 WHSK 매도, 600 WHSK 매수, 잔량 DEX 허용)과 동일 DEX 호가를 두 리비전에 재생했다. 매수자의 서명 최소이득은 0.220000 USDT다. 이전에는 후보가 0건이었다. 변경 후 직접 600 WHSK와 DEX 400 WHSK를 결합한 후보 1건이 승인되어 매도자 0.089994, 매수자 0.220000, 합계 0.309994 USDT의 예상 순절감액을 기록했다. 공급된 서명·가스 예산·포함 시점 DEX 재견적과 각 지갑 이전 이벤트를 검증했다. 서비스료는 0이다.

이전 정책은 정산을 제출하지 않았다. 새 정책의 포크 영수증은 953,223 gas이며, 유효 가스 가격 604,748,318,648 wei를 곱한 **0.576460006546602504 HSK**가 정산 전후 운영자 지갑 차액과 일치했다. 이 수치는 해당 포크의 정산 트랜잭션 비용이다. 공개 체인의 실현 절감액·배포비·서버 운영비는 이 측정에 포함되지 않는다. [포크 영수증 및 입력](../../reports/dual-market/retail-unequal-fork.json) · [같은 입력으로 재생한 전후 결과](../../reports/dual-market/retail-policy-comparison.json)

```sh
PYTHONPATH="$baseline_dir" .runtime/venv/bin/python scripts/demo/compare_retail_policy.py --fork-evidence reports/dual-market/retail-unequal-fork.json
PYTHONPATH=. .runtime/venv/bin/python scripts/demo/compare_retail_policy.py --fork-evidence reports/dual-market/retail-unequal-fork.json
# 새 격리 포크에서 정산 영수증을 다시 측정
.runtime/venv/bin/python -m backend.tests.authorized_fork --unequal
```

### 실제 메인넷 실행기

팀 지갑 파일럿의 환경변수, 배포 및 긴급 중단 명령은 [운영 가이드](AGENT-CLI.md)를 따른다.

`backend.app.execution.authorized`는 로컬 운영자 전용 한 건 실행기다. 기본 웹 데모에는 메인넷 전송 키가 없다. 승인 파일의 첫 번째 주문이 요청자이고 나머지는 기존 확정 반대 주문이다. 실행 가능한 검토 완료 배포가 있어야 한다. 체인 177에서 검토한 QuotedRetailSettlement의 주소, 실제 runtime bytecode의 Keccak 해시와 operator가 일치해야 한다. 환경변수만 설정해 거래가 제출되는 경로는 없다.

1. `forge build --offline --root contracts`로 ABI를 만든다. 운영자는 승인 파일을 저장소 밖에 준비한다. `Authorization` 모델의 JSON 스키마는 아래 명령으로 확인한다.
2. 각 참가자의 `order`에 기존 WHSK·USDT 주소, 방향, 수량·가격 한도·nonce·기한·DEX 및 부분 체결 권한, 총비용 상한과 최소이득을 넣는다. 재사용 승인은 `reusedAllowance=true`로 명시한다. 이번 주문에 필요한 신규 승인을 이미 실행했다면 `reusedAllowance=false`와 해당 `approvalReceipt`를 넣는다. 체결 시점의 잔액과 allowance는 시뮬레이션과 계약이 재검사한다.
3. `--messages`로 출력된 주문자별 정책·정산 EIP-712 메시지를 해당 지갑에서 각각 검토하고 서명한다. 결과를 `policySignature`, `settlementSignature`에 넣는다. `approvedWallets`, `maxWHSKRaw`, `gasPriceCapWei`, `gasLimit`, `operatorBudgetWei`, `expires`에 승인받은 한도만 사용한다. 메인넷 실행기에서 정산 서명의 서비스 수수료 한도는 0이다.
4. 기본 명령은 견적·가스 상한·최근 상태에서의 동일한 콜을 검사한다. 명시적으로 전송을 승인할 때만 `--submit`을 사용한다. 사용자 획득 이득에서 이미 사용한 승인비를 반영하고, 직접 경로는 운영자 가스 및 데이터 비용 상한을 보충할 비용까지 초과해야 제출한다. DEX 기준선에서 회피한 가스비는 보수적으로 0을 인정한다.
5. 주문별 제출 해시를 전송 전에 기록한다. 모호한 통신 실패나 대기 후 같은 명령을 다시 실행하면 기존 해시를 조회한다. revert는 실패와 gasUsed를 반환한다. 포크와 메인넷 영수증은 별도 도메인에서 확인한다.

```sh
.runtime/venv/bin/python -c 'import json; from backend.app.execution.authorized import Authorization; print(json.dumps(Authorization.model_json_schema(), indent=2))'
.runtime/venv/bin/python -m backend.app.execution.authorized /private/path/approved.json --messages
.runtime/venv/bin/python -m backend.app.execution.authorized /private/path/approved.json
.runtime/venv/bin/python -m backend.app.execution.authorized /private/path/approved.json --submit --keystore /private/path/operator-keystore.json
```

실제 메인넷 네트워크 비용은 L2 가스, HSK의 가스 오라클이 제공하는 L1 데이터 비용 상한 및 체인 운영 수수료를 검사한다. 신규 승인은 지불자·토큰·spender·영수증 블록을 대조한다. 거래에 포함되기 전 풀 상황이 바뀌면 QuotedRetailSettlement가 기준 및 잔량 견적의 일치를 다시 검사한다. 실패 시 이미 사용된 네트워크 비용은 남는다. 실제 메인넷 지갑이나 서명 파일은 배포물에 포함하지 않는다.

## 기관 시장

기관 데모는 USD/HKD 외환과 WHSK·WETH·WBTC의 USD 또는 HKD 결제를 모의한다. 수량은 USD·WHSK 1개, WETH 0.0001개, WBTC 0.00001개 단위로 서명한다. 가격은 수량 한 단위당 결제 통화의 백만분율로 표현한다. 매도는 비용 차감 후 수령액을 최대화하고 매수는 비용 포함 지급액을 최소화한다. 서명은 거래 자산과 결제 통화를 포함한다. 잔량 RFQ는 선택한 쌍과 방향, 남은 수량 단위를 보낸다. 로컬 EVM 영수증은 전용 테스트 토큰 이전을 검증한다. 공개 테스트넷 실행 권한은 USD/HKD에 한정된다.

동일한 규칙의 정렬된 UTF-8 JSON(정수 금액, 영문 고정 열거형, 허용 목록 정렬)에 도메인 문자열과 NUL을 붙여 Keccak-256을 계산한다. 커밋에는 자산, 방향, 수량, 가격, 거래 상대, 경로, 만료, RFQ·정산 권한, 세션, ID, nonce와 32바이트 무작위 salt가 들어간다. 기관 데모는 브라우저의 일회용 secp256k1 키로 이 커밋을 서명한다. 등록된 발신자 주소 및 세션 범위와 서명을 대조한다. 암호문은 libsodium sealed box로 생성한다. 파이썬과 브라우저의 상호 운용성은 실제 브라우저 시험에서 확인했다.

서버는 메모리에서만 암호화 키와 합성 장부를 관리한다. 세션 간 주문장과 키를 공유하지 않는다. 복호화된 주문, 서명, 선택하지 않은 견적을 공개 API에 기록하지 않는다. 일반 서버 프로세스 내부 메모리는 운영자가 열람할 수 있다. 이 빌드의 Simulated TEE는 하드웨어 격리를 제공하지 않으며 실제 원격 증명을 요구하면 공개키 전달부터 거부한다. 실제 기관용 키 관리·신원 확인·검토 이미지와 공개키에 대한 증명 검증은 미구현이다.

기관 데모는 한 세션의 사전 등록된 합성 확정 주문을 사용한다. 기본 화면에서 새 Auto Trade는 독립 시나리오를 연다. 같은 세션에서는 서명된 주문의 nonce/ID와 잔량을 잠금 안에서 검사·차감한다. 순수령액에는 선택한 상대별 정산·네트워크·서비스 비용 모델을 적용한다. 개별 매수자에게 유효한 대안이 없으면 매수자 절감액은 N/A다. 승인된 전량 경로가 없을 때만 사전 지정된 최대 두 곳에 동일 잔량을 요청한다. 전송 객체에는 자산, 방향, 요청 잔량만 포함한다. 데모 비용 원가는 합성 가정이고 실제 온체인 가스는 별도로 측정한다.

### 테스트넷

기본 MockInstitutionalAdapter는 견적을 모의 수락한다. 전용 프로세스에서만 HSKTestnetAdapter를 활성화한다. 브라우저 경로의 정산 권한은 서명된 주문의 delivery 필드와 로컬 운영자 일회용 코드에 묶여 있다. 온체인 정산 권한은 기관의 자기 키에 있다. 기관 키가 원본 주문 커밋, 방향, 전체 수량, 한도 가격, 만료, 허용 거래 상대 목록을 EIP-712 Mandate로 서명하고, InstitutionalSettlement가 서명·만료·허용 상대·한도 가격·수량 일치·같은 주문의 재정산 금지를 온체인에서 강제한다. 운영자 키는 배포, 테스트 토큰 발행, 가스 납부와 전송만 맡으며 이 조건을 바꿀 수 없다. 거래 상대 B–E의 키는 서버가 생성한 모의 키로 실제 상대방 승인이 아니다. CLI는 별도의 institution 키로 서명하고, 브라우저용 서명 도우미(`signSettlementMandate`)는 있으나 현재 화면 흐름은 이를 호출하지 않는다. 데모 컨트랙트는 체인당 한 번 배포되며 deployment.json과 서명된 정산 원문이 충돌 복구 기록 역할을 한다. 정산 어댑터는 원본 주문 및 RFQ 기록을 온체인으로 보내지 않는다. 단일 호출 안의 한 이전이라도 실패하면 전체 토큰 이전이 롤백된다.

`make institution-testnet`은 `.runtime/institution-testnet`의 전용 테스트 지갑을 사용한다. 최초 사용 시 로컬에 암호화 키스토어와 테스트 전용 비밀번호 파일을 소유자 전용 권한으로 생성한다. 로컬 운영자가 두 파일을 모두 읽을 수 있다. 두 파일은 Git 및 소스 ZIP에서 제외된다. 초기 잔액이 0이면 수신 주소를 출력하고 배포 전에 중단한다. 체인 133에서 해당 주소에 테스트 HSK가 들어오면 같은 명령으로 진행할 수 있다. 선택한 거래처의 테스트 잔액과 allowance만 초기화한다. 정산 해시는 deployment.json의 배포 해시와 별도의 submission.json에 기록된다. 같은 상태 디렉터리는 재제출하지 않는다. [HashKey 공식 네트워크 정보](https://docs.hskchain.net/docs/Build-on-HashKey-Chain/network-info) · [공식 테스트넷 수도꼭지](https://faucet.hsk.xyz/)

HashKey 테스트넷(체인 ID 133)에서 기관 데모 배포와 테스트 토큰 정산 각 1건의 성공 영수증을 읽기 전용 RPC로 재확인했다. 배포 블록 36,430,972와 정산 블록 36,431,008의 기관 정산 계약 실행 코드 4,126바이트는 포팅 커밋 `cde064b`를 같은 설정으로 컴파일해 재현한 코드와 일치했다. 원본 배포 커밋 `72fc440`과 포팅 커밋은 같은 계약 소스를 사용한다. [테스트넷 영수증 및 재현 방법](../../reports/dual-market/institution-testnet-evidence.json)

## 재현한 시험

| 실행 | 결과 |
|---|---|
| 수정 전 통합본 | 브라우저 7, Python 27, 아카이브 Solidity 30, 통합 Solidity 20 통과 |
| `make test` | 브라우저 16, 통합 Python 81, 아카이브 Solidity 30, 통합 Solidity 26 통과 |
| 기존 시장 및 분석 체크아웃 | Python 22 + 백테스트 검산 6 + 별도 직접정산 Solidity 14 통과 |
| `make backtest` 및 `make interfaces` | 656개 보관 로그, 채택된 610건, 견적·정산 기준 재검산. 기존 엔진 인터페이스 11개와 계약 벡터 2개 검증 |
| `make test-fork` | 고정 블록 Quoter 3건, 정산 7개 사례, 조건부 fallback과 유동성 변화 시험 2건 |
| `make test-authorized-fork` | 체인 ID 177의 격리 Anvil에서 2개 정책·정산 서명 쌍, 비용 상한 및 견적 고정 계약을 거쳐 실제 포크 영수증 대조 |
| `make test-institution-ui` | 두 브라우저 세션에서 암호화한 HSK/USD 주문의 대기, 부분 체결, 잔량 취소 확인 |
| `make institution-testnet` | 공개 RPC 체인 ID 133 확인. 테스트 HSK 잔액 0으로 제출 전 중단 |
| 실제 TEE·HTP·기관 성과 | 검증 환경, 접근권, 실제 주문 표본 없음 |

기관 시나리오에는 단독 MM, 복수 기관, 혼합, 제한 RFQ, 무응답, 만료, 변조, 위조, 중복 제출, 동시 재사용, 가격·경로·상대 권한 검사가 포함된다. 기본 화면은 1440×810과 모바일 폭에서 시험했다. 민감 주문은 업무용 LLM이나 외부 HTTP 서비스에 보내지 않는다. 테스트에서 네트워크 연결을 차단한 상태로 암호화 경로를 실행하고 공개 응답·로그를 점검했다.

과거 재생 화면은 제출된 역사적 순액을 사용한다. 이번 체인 177 포크 실행기의 합산 사용자 개선 추정은 0.309994 USDT다. 여기서는 양측 DEX 견적을 같은 시작 블록에서 독립적으로 조회했고 기존 토큰 승인과 서비스료 0을 적용했다. 운영자가 부담하는 체인 비용은 별도 예산 및 경제성 검사에 반영했다. 역사적 순차 DEX 실행과 비용 모델이 달라 두 순액을 같은 성과로 합산할 수 없다.
