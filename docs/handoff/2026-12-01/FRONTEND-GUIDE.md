# HSK Dual-Market 프론트 수정 구현 가이드 (2026-12-01)

메인 화면 "/"에서 우리가 만든 기능(경로 비교, 서명 한도 집행, 온체인 취소, 정산 기록, 재접속 복원, AI 판단)이 거의 보이지 않는다. 기존 화면의 배치와 규칙은 그대로 두고, 이미 백엔드에 있는 결과를 사용자가 볼 수 있게 연결하고, 시나리오 밖 행동에서 생기는 오류를 고친다. 새 페이지, 새 디자인, 새 의존성은 만들지 않는다. 완료는 e2e 테스트로 판정한다.

이 문서는 팀원이 AI 코딩 도구에 그대로 넣어 쓰는 것을 전제로 쓴다. AI는 1절의 규칙을 먼저 지키고, 3절의 항목을 우선순위 순서대로 처리한다.

**먼저 읽을 판단 기준 문서**
- [백엔드 작업 인계](HANDOFF.md): 현재 브랜치 상태, 재현 결과, 서버 쪽 완료 조건을 확인한다.
- [기획안 원문](../2026-11-30/proposal-original.md): 개인·기관이 지원할 거래 흐름과 승인 조건을 정한다. 개인 이득 차이만으로 거절하는 3% 규칙은 이번 사용자 결정으로 제거한다. 작은 쪽의 수수료 전 순절감액 3%는 시연 수수료 상한으로 유지한다.
- [해커톤 사용자 흐름 분석](https://github.com/THISISMYCOSMOS/hsk-dual-market/blob/9750d03/docs/dual-market/hackathon-user-flow-patterns.md): 해커톤 수상작(Nalvis, Avow, Waypoint, ALMA)과 시중 제품의 사용자 흐름을 분석한 문서. 이 가이드의 "사용자 흐름 기준"은 이 문서의 다섯 패턴(판단 위임, 실행 전 이해, 중간 상태 표시, 멈춤과 복구, 완료 검증)과 마지막 장면("첫 주문 뒤 시장이 회복했을 때, 다시 열면 중단 이유·팔린 양·남은 양을 알 수 있는가")을 말한다.
- [빌드 완료 기준표](../2026-11-30/build-criteria-original.md): 수상작 레포 분석으로 만든 빌드 완료 기준. 이 가이드의 "빌드 기준 공통 N번", "시나리오 N번"은 이 문서의 번호다. 시나리오 6의 당일 4만 달러 가용액은 기획안의 정산시간 근거가 확보될 때 다룬다. 시나리오 7은 기획안에 명시된 모의 RFQ 범위에서 I항으로 확인한다. 실제 HTP 연동과 메인넷 거래는 별도 목표다.

구현 범위와 거래 조건은 기획안과 이후 사용자가 확정한 변경을 따른다. 기준표는 그 범위를 입증할 입력·화면·실행 기록을 정한다. 기획안과 기준표가 다른 지점은 판정과 함께 보고한다.

## 1. 작업 규칙 (AI가 반드시 지킬 것)

- **브랜치:** `claude/integration-ui`에서 새 브랜치 `ui/visibility`를 만들어 작업한다. 이 통합 브랜치는 기관(`72fc440`), 개인(`claude/retail-fixes-round2-wip`), LLM(`claude/llm-agent`) 작업을 합친 것이다. `main`에는 손대지 않는다.
- **환경:** Linux 또는 macOS(WSL Ubuntu 포함). 네이티브 윈도우에서는 백엔드가 뜨지 않는다. 준비는 `make setup`, 전체 테스트는 `make test`다. venv 생성이 실패하면 `uv venv --seed --python 3.12 .runtime/venv`로 먼저 만든 뒤 `make setup`을 다시 돌린다.
- **e2e 실행:** `cd frontend && npx playwright test <파일명 일부>`. Playwright가 `scripts/integration/dev.py --test`로 MOCK 모드 서버(`http://127.0.0.1:5188`)를 직접 띄운다. 백엔드 API는 프론트에서 `/engine/...` 경로로 호출한다(예: `/engine/orders`).
- **고치면 안 되는 것:**
  - 컨트랙트(`contracts/`)
  - `backend/app/execution/authorized.py`(테스트넷 실행기)
  - 기존 테스트의 삭제, `skip`, `xfail`, `.only`
  - 기존 화면 문구 삭제(바꿀 때는 보고에 이전 문구와 새 문구를 적는다)
- **하지 말 것:** 새 npm·pip 패키지 추가, 키·비밀번호를 파일에 쓰기, 테스트넷·메인넷 전송, 커밋 메시지 없는 대량 포맷 변경.
- **확인 후 진행:** 이 문서와 코드가 다르면(파일·줄 번호가 안 맞는 경우 포함) 추측으로 메우지 말고 실제 코드를 기준으로 하되, 보고에 차이를 적는다. 3절의 "확인할 것"은 코드를 읽고 결론을 낸 뒤 진행한다.
- **테스트 규칙:** 항목마다 `tests/e2e/visibility.spec.cjs`에 e2e 테스트를 추가한다. 백엔드를 바꾼 항목은 `backend/tests/test_visibility_api.py`에 pytest를 추가한다. 새 테스트는 수정 전 코드에서 실패하고 수정 후 통과해야 한다. 두 경우의 실행 결과 마지막 줄을 보고에 붙인다.

## 2. 지켜야 할 기존 화면 규칙

| 항목 | 규칙 | 근거 |
|---|---|---|
| 배치 | "/"는 `<main class="workspace">` 카드 하나다. 위에 `.mast`(로고, Retail/Institutional 탭), 가운데 2단 `.panels`(왼쪽 `.trade-card`, 오른쪽 `.result-card` 또는 `PreorderHistory`), 아래 footer(모드 문구, `role=status`, Details 버튼)와 Details `dialog`가 있다. 680px 아래에서는 1단이 된다. | `frontend/src/DualMarket.tsx`, `frontend/src/dual.css:11-115` |
| 스타일 | 일반 CSS(`dual.css`)만 쓴다. 클래스 이름은 접두사 없는 kebab-case이고 `.workspace` 아래에 둔다. CSS 변수는 없고 색은 기존 hex만 쓴다: 강조 `#6adac5`, 양수 `.positive`(`#4ade80`), 오류 `#ffbaaa`, 보조 글자 `<small>`(`#bdbdbd`, .8em). | `dual.css` |
| 목록 행 | 주문 목록은 `.standing-book li`이다. 첫 줄 `<div>`에 `<strong>`(주문 요약)과 `<b>`(상태), 그 아래 보조 정보는 `<small>` 한 줄씩 쓴다. | `Preorders.tsx:250-300` |
| 상태 문구 | 상태 코드는 `labels` 맵으로 바꿔 보여준다. 체결은 `.positive`를 쓴다. | `Preorders.tsx:181-190` |
| 숫자 | `fmt`(en-US, 소수 5자리까지), `gain`("+" 붙임)을 쓴다. 단위는 값 뒤에 붙인다("0.12 USDT"). | `DualMarket.tsx:49-51` |
| 언어 | "/"의 문구는 영어다. 한국어 오류는 `preorderError`(`preorderText.ts`)가 영어로 바꾼다. 예외로 LLM 추가 기능(`IntentAssist.tsx`, `AgentNote.tsx`)은 한국어를 유지한다. | `DualMarket.tsx`의 `lang="en"` |
| 기존 표시 | 빈 결과 "—", 빈 목록 "No conditional orders yet.", 조회 전 "Retrieving order…", 조회 실패 `role=alert` "Order status unavailable. Retrying…". | `Preorders.tsx:236-247` |

새 요소는 반드시 위 패턴 중 하나를 재사용한다. 예를 들어 새 정보는 `<small>` 한 줄, 새 버튼은 기존 `.outline` 버튼, 상태는 `labels`에 추가한다.

## 3. 작업 항목 (우선순위 순)

시간이 부족하면 H의 추가 표시와 G의 부수 사례부터 줄인다. A~D의 복구·취소·결과 확인, E의 승인 경로 확인, I의 기관 시연 진입점과 모의 RFQ 확인은 빌드 판정에 포함한다.

### A. 탭을 닫았다 다시 열어도 주문이 보이게 한다

- **이유:** 지금은 탭을 닫으면 주문 목록이 "No conditional orders yet."로 비어 버린다. 서버는 앱이 닫혀 있어도 주문을 계속 지켜보고 멈추는데, 다시 열었을 때 사용자가 그 결과를 확인할 방법이 없다. 빌드 기준 공통 4번(실패 후 복구, "다시 조회했을 때 이미 확정된 결과와 남은 작업이 복원")과 시나리오 5번(재접속 후 확정량·남은 양·보류 사유 복원)을 화면에서 충족하지 못하는 가장 큰 원인이다.
- **지금 상태:** 주문 ID를 탭 단위 `sessionStorage`의 `hsk-preorders-retail`, `hsk-preorders-institution`에만 저장한다(`DualMarket.tsx:262-275`). 기관 영수증 토큰 `hsk-private-receipt`, 포크 진행 주문 `hsk-fork-primary`도 `sessionStorage`다(`DualMarket.tsx:301-382`). `GET /orders`는 최근 100건을 소유자 구분 없이 돌려준다(`backend/app/api/main.py:157`).
- **바꿀 것:**
  1. 개인 주문 ID는 지갑별로 브라우저에 저장한다. 읽기와 쓰기는 `try/catch`로 감싸고 기존 값은 소유 지갑을 확인한 뒤 옮긴다. 기관 영수증 토큰은 그 자체가 조회 권한이므로 개인 주문 ID와 같이 옮기지 않는다. 기관 탭 재접속에 필요한 조회 권한과 수명을 먼저 확인하고, 공용 기록·로그에 토큰이나 주문 원문이 남지 않게 한다.
  2. 개인 주문은 지갑 주소로도 다시 찾는다. `GET /orders`에 `maker` 쿼리 인자를 추가하고, `order.maker`가 같은 것만 돌려준다(대소문자 무시). 화면은 지갑이 연결되면 `/engine/orders?maker=<주소>`로 받은 ID를 저장된 ID와 합친다(중복 제거, 최신순).
  3. 지갑 주소를 어디서 얻는지는 `wallet.tsx`와 `LocalOrder.tsx`를 읽고 기존 값을 재사용한다. 새로운 지갑 연결 흐름은 만들지 않는다. 지갑을 바꾸면 이전 계정의 목록·진행 표시를 새 계정의 주문으로 섞지 않는다. 주소 필터는 목록 분류에 쓰며 기관 영수증의 조회 권한과 별개다.
  4. 브라우저만 닫았다 여는 경우와 서버가 다시 시작된 경우를 따로 시험한다. 기관 서버의 `DemoRelay.jobs`는 메모리에 있고, 서버가 다시 시작되면 영수증 조회가 404일 수 있다. 조회할 수 없으면 결과 미확인과 확인 방법을 표시하며 새로 서명하거나 다시 제출하도록 유도하지 않는다. 서버 재시작 복구는 승인된 영수증 조회가 연결된 뒤 판정한다.
- **e2e:** 주문을 넣고 `browser.newContext()`로 새 컨텍스트를 연 뒤, 같은 테스트 지갑으로 "/"를 열고 Conditional order 탭을 눌렀을 때 그 주문 행이 보인다. 같은 컨텍스트에서 페이지를 닫고 다시 열어도 보인다. 다른 지갑으로 바꿨을 때 이전 지갑의 주문이 섞이지 않는다. 제출 응답 유실 때 같은 주문 식별자로 조회하고, 새 주문이나 추가 전송이 발생하지 않았는지 확인한다.
- **pytest:** `GET /orders?maker=A`가 A의 주문만 돌려준다.

### B. 메인 화면에서 주문을 취소할 수 있게 한다

- **이유:** 사용자 흐름 기준의 "멈추고 복구할 수 있게 한다"를 지금은 충족하지 못한다. 취소 기능(오프체인 서명 취소, 포크의 온체인 취소 `cancelAsExecutor`)은 백엔드에 다 있는데, 버튼은 숨겨진 `#Orderbook` 화면의 "오프체인 취소"뿐이다(`backend.tsx:276-305`). 심사위원이나 사용자는 그 화면을 찾지 못한다.
- **지금 상태:** `GET /orders/{id}/cancel-typed-data`로 서명할 데이터를 받고, 서명을 `POST /orders/{id}/cancel`에 보내면 된다(`main.py:234-245`). FORK 모드에서는 운영자가 온체인 취소를 보내고, 영수증을 기다리는 동안 `CANCEL_PENDING`, 노드가 거부하면 `CANCEL_FAILED`가 된다. `labels`에 `CANCEL_PENDING`이 없어서 코드가 그대로 보이고, 목록 갱신은 `FILLED/EXPIRED/CANCELLED/UNFILLED`에서만 멈춘다(`Preorders.tsx:218`).
- **바꿀 것:**
  1. 개인 주문의 `OPEN` 행(부분 체결 포함)에 `.outline` "Cancel" 버튼을 둔다. 누르면 기존 서명 함수로 취소 데이터를 서명해 보낸다. 서명 함수는 `backend.tsx`의 취소 구현과 `LocalOrder.tsx`의 주문 서명을 읽고 같은 방식으로 쓴다.
  2. `labels`에 `CANCEL_PENDING: "Cancelling…"`을 추가한다. `CANCEL_FAILED`는 이미 "Cancel failed"가 있다. `CANCEL_FAILED` 행에는 다시 취소할 수 있도록 버튼을 남긴다.
  3. 누른 뒤 응답이 올 때까지 버튼을 비활성화하고 문구를 "Cancelling…"으로 바꾼다. 실패하면 행 안에 `<small role="alert">`로 영어 오류를 보여준다(`preorderError` 재사용).
  4. 기관 주문의 취소는 이번 범위에서 뺀다(백엔드 경로가 없다).
- **e2e:** 주문을 넣고 Cancel을 누르면 "Cancelling…" 또는 "Cancelled"가 보이고, 최종적으로 `/engine/orders/<id>`의 상태가 `CANCELLED`다. 체결된 주문에는 Cancel 버튼이 없다.

### C. 주문이 기다리거나 끝난 이유, 체결량과 남은 양을 보여준다

- **이유:** 지금 `OPEN` 행은 "Watching for a matching order with positive net savings." 한 줄뿐이고, 만료·미체결·취소된 행에는 체결량도 남은 양도 이유도 없다. 서버는 이유를 이미 계산한다(`INSUFFICIENT_SAVING`, `COST_BOUND_UNKNOWN`, `NO_MATCH`, `backend/app/optimizer/search.py:84-142`, `backend/app/agent/worker.py:78`). 사용자 흐름 기준의 "중간 상태를 보여준다"와 마지막 장면("다시 열었을 때 중단 이유, 이미 팔린 양, 남아 있는 양을 알 수 있는가")을 직접 충족하는 항목이다.
- **지금 상태:** `OrderView`는 `netSavingMicroUSDT, orderId, order, remaining, status`만 있다(`backend/app/schemas/results.py:78`). 개인 행의 `read()`는 `/orders/{id}`만 부르고 `/retail/orders/{id}/result`를 부르지 않는다(`Preorders.tsx:108-126`). `/retail/orders/{id}/result`는 FORK 실행(`FORK_CONFIRMED`)만 "Confirmed"로 처리하고 MOCK 실행(`MOCK_CONFIRMED`, `backend/app/execution/mock.py:35,103`)은 "Failed"로 돌려준다(`main.py:188-232`).
- **바꿀 것:**
  1. `OrderView`에 `lastReason: str | None`을 추가한다. 그 주문의 가장 최근 `quotes.comparison`에서 실행이 안 된 이유를 꺼낸다. 이유 코드는 서버에 이미 있는 것만 쓴다.
  2. 화면은 이유 코드를 영어 한 줄로 바꿔 `OPEN`·`UNFILLED`·`EXPIRED` 행의 `<small>`에 보여준다. 문구는 `backend/app/trace.py:164-171`의 한국어 뜻을 따른다. 예: `INSUFFICIENT_SAVING` → "Waiting: net saving after costs is below your minimum.", `COST_BOUND_UNKNOWN` → "Waiting: cost limit could not be confirmed.", `NO_MATCH` → "Waiting: no matching order yet."
  3. 끝난 행(`FILLED`, `EXPIRED`, `UNFILLED`, `CANCELLED`)에는 "Filled x WHSK · Remaining y WHSK"를 `<small>`로 보여준다. 값은 `order.fixedAmount`와 `remaining`으로 계산한다.
  4. 개인 `FILLED` 행은 해당 주문이 참여한 체결 기록에서 경로·확정 수량·비용을 조회한다. 화면에 연결하기 전에 결과 API를 주문별 체결 내역(`fills.order_id`)과 대조한다. 현재 MOCK 체결에서 양쪽 주문이 모두 `FILLED`인데 결과 API는 한쪽을 `Failed`, 상대를 `Submitting`으로 돌려준다. 견적을 만든 주문 이외의 상대 주문과 여러 차례에 나눠 체결된 주문도 확인한다.
  5. MOCK 영수증에는 `participants`와 모의 잔액 변화가 있고 거래 해시는 없다. MOCK 확정은 모의 체결로 표시하고, FORK에서 실제 영수증과 대조한 수량·비용 및 견적 당시 추정 순절감액은 구분한다. 이미 낸 승인비 등 주문별 실제 비용을 확인할 수 없으면 미확인으로 표시한다.
- **e2e:** 순절감이 최소값에 못 미치는 주문을 넣으면 행에 "net saving after costs is below your minimum"이 보인다. 부분 체결 뒤 만료된 주문 행에 "Filled"와 "Remaining"이 둘 다 보인다. 체결된 개인 행에 "Direct ·" 또는 "DEX ·" 경로가 보인다.
- **pytest:** `lastReason`이 실제 비교 결과의 이유와 같다. 서명된 양쪽 주문을 MOCK에서 실제로 체결시킨 뒤 두 주문 ID 모두 같은 실행을 조회할 수 있고, 합계는 주문별 체결량·잔량·비용과 맞는다. MOCK에서 탐색기 링크가 생기지 않는다.

### D. 정산 거래 해시와 탐색기 링크를 보여준다

- **이유:** 이 서비스에서 실제로 체인에 남는 단계는 정산 하나다. 그런데 메인 화면에는 해시가 없고, Details 대화상자의 `l2FeeWei` 같은 원시 값만 있다(`DualMarket.tsx:93-160`). 빌드 기준 공통 2번(화면 결과와 최종 데이터 일치)과 "완료를 검증할 수 있게 한다"를 사용자가 직접 확인할 수 있게 하는 최소 장치다. 해시는 콘솔 화면(`Trade.tsx:233`, `Reports.tsx:121`)에만 링크로 있다.
- **바꿀 것:**
  1. 결과에 `details.txHash`가 있으면 결과 카드의 `Route` 아래와 체결 행에 `<small>Settlement · <a>0x1234…abcd</a></small>`를 보여준다. 줄이는 방식은 콘솔의 `short()`를 재사용한다.
  2. 링크 주소는 체인별 설정으로 둔다. 메인넷(177)은 `https://hsk.blockscout.com/tx/<hash>`다. 테스트넷(133) 탐색기 주소는 HashKey Chain 공식 문서(docs.hskchain.net)에서 확인한 뒤 넣는다. 확인하지 못하면 링크 없이 해시만 보여주고 보고에 적는다. 포크와 로컬은 링크 없이 해시만 보여준다.
  3. 기관 테스트넷 정산 결과("Confirmed")에도 같은 방식으로 해시를 붙인다. 기관 응답에 해시가 있는지 `backend/app/institutional/api.py`와 `relay.py`에서 확인한다.
- **e2e:** MOCK에서 해시가 없는 결과는 해시 줄이 없다. 해시가 있는 결과(응답을 `page.route`로 고정해도 됨)는 `a[href*="/tx/0x"]` 또는 해시 텍스트가 보인다.

### E. 개인 경로 비교와 선택 이유를 결과 카드에 보여준다

- **이유:** 이 서비스의 핵심은 첫 체결 전에 DEX와 직접 매칭을 비교해서 더 나은 경로를 고르는 것이다(빌드 기준 시나리오 1번). 지금 결과 카드에는 고른 경로의 구간만 나오고, 어떤 후보와 비교해서 왜 골랐는지는 숨겨진 콘솔 화면에만 있다. 기관 쪽에는 같은 표시(`RouteComparison`)가 이미 있어서 재사용할 수 있다.
- **지금 상태:** `RouteComparison` 컴포넌트와 `.route-comparison`, `.route-row` CSS가 있다(`Preorders.tsx:133-176`). 데이터 모양은 `Result.routeComparison`이다(`DualMarket.tsx:31-40`: `rows[{route, net, selected, difference}]`, `baseline`, `extraVsBaseline`, `note` 등). 개인 비교 결과는 `/quotes/{id}`의 `comparison`에 있지만 개인 미리보기 응답에는 실려 오지 않는다.
- **바꿀 것:**
  1. 개인 미리보기(Quote preview)와 `/retail/orders/{id}/result` 응답에 `routeComparison`을 채운다. 후보는 최소 "Direct + DEX"와 "DEX only" 두 줄이고, 각 후보의 비용 반영 후 금액(`net`)과 선택 여부를 넣는다. `note`에는 선택 이유를 영어 한 문장으로 넣는다(예: "Direct matching saves more after costs than the DEX-only route.").
  2. 결과 카드에서 `Route` 바로 아래에 `RouteComparison`을 그린다. 새 CSS는 만들지 않는다.
  3. 같은 블록·체결 수량의 비교만 표시한다. 새 반대 주문 대기는 0초다. 1.5초 안에 견적이 없거나 늦은 경로는 미확인으로 표시한다. 서명상 부분 체결이나 DEX 전환이 허용되지 않으면 참고 견적과 실제 실행 가능 경로를 구분한다.
  4. 미리보기에서 비용을 표시할 때 사용자 승인비·서비스 수수료와 운영자 정산비의 부담 주체를 구분한다. 별도 서비스 수수료 승인이 없는 주문의 수수료는 0으로 표시한다. 유료 경로를 시연하려면 양쪽이 서명한 수수료 한도와 영수증까지 확인한다.
- **e2e:** Quote preview 실행 후 `[aria-label="Route comparison"]`에 "Selected"가 정확히 한 번 보인다.

### F. 기다리는 동안의 표시를 고친다

- **이유:** 정산 대기 문구 "Awaiting settlement receipt", "Awaiting order reconciliation"이 오류 칸(`.error-msg`, `role=alert`, 붉은 글씨)에 나온다(`DualMarket.tsx:359, 403`). 정상적으로 기다리는 중인데 사용자는 실패로 읽는다. 또 지갑 서명을 기다리는 동안 버튼 문구가 그대로여서(`LocalOrder.tsx`의 `working`) 멈춘 것처럼 보이고, 주문을 넣는 동안 오른쪽 목록은 아무 변화가 없다.
- **바꿀 것:**
  1. 위 두 대기 문구는 `setError` 대신 별도 상태로 옮기고, footer의 `role=status` 또는 결과 카드의 `<small>`에 일반 글씨로 보여준다. 제출 전 차단, 제출 후 결과 미확인, 확정 실패를 각각 표시한다. 체인 영수증이 성공했지만 잔액 대사가 맞지 않으면 정산 확인과 대사 확인 필요를 분리하고, 재제출을 안내하지 않는다.
  2. `LocalOrder.tsx`에서 서명을 기다리는 동안 버튼 문구를 "Waiting for wallet signature…"로 바꾼다. 서명을 거부하거나 창을 닫으면 원래 문구로 돌아가고, 영어 안내 한 줄을 보여준다.
  3. 주문 등록 요청이 진행 중일 때 주문 목록 맨 위에 "Placing…" 행을 임시로 보여준다.
- **e2e:** `/engine/orders` 응답을 `page.route`로 2초 늦추면 "Placing…" 행이 보인다. 정산 대기 중에는 `.error-msg`가 없다.

### G. 시나리오와 다르게 행동했을 때의 오류를 고친다

- **이유:** 데모와 심사에서 사용자는 우리가 짠 순서대로만 움직이지 않는다. 시나리오 밖 행동에서 화면이 멈추거나, 원시 오류 코드가 보이거나, 같은 주문이 두 번 나가거나, 상태가 사라지면 기능이 있어도 신뢰를 잃는다. 빌드 기준 공통 4번(실패했을 때 멈추고 복구, 같은 행동이 두 번 일어나지 않음)을 화면 쪽에서 지키는 작업이다.
- **방법:** 아래 후보를 MOCK 모드에서 하나씩 e2e로 재현하고, 실제로 문제가 있는 것만 고친다. 문제가 없으면 고치지 않고 "문제 없음"으로 보고한다. 아래 목록은 아직 확인하지 않은 후보이며, 결함이 확정된 것이 아니다.

| # | 사용자 행동 | 문제로 보는 결과 |
|---|---|---|
| G1 | "Place conditional order"나 "Sign & place order"를 빠르게 두 번 누른다 | 주문이 두 번 생긴다, 목록에 같은 주문이 두 줄 |
| G2 | 지갑 서명 창에서 거부하거나 창을 닫는다 | 버튼이 계속 비활성화되어 있다, 오류가 안 보인다 |
| G3 | 수량에 0, 음수, 빈 값, 소수 자리가 너무 많은 값, 아주 큰 값을 넣는다 | 서버 오류 코드가 그대로 보인다, 화면이 멈춘다, 잘못된 주문이 등록된다 |
| G4 | 만료 시각을 과거나 아주 짧게 잡는다 | 등록 후 바로 이유 없이 사라진다 |
| G5 | 주문 중(Placing/Submitting)에 Retail↔Institutional 탭이나 Quote preview↔Conditional order 탭을 바꾼다 | 진행 중 상태를 잃는다, 다른 탭 결과가 섞인다 |
| G6 | 포크 정산 중(Submitting)에 새로고침한다 | 진행 주문을 잃는다, 같은 주문을 다시 보낸다 |
| G7 | 이미 체결된 주문을 취소한다(B 구현 후, 두 탭에서 동시에) | 원시 오류 코드가 보인다, 상태가 틀리게 표시된다 |
| G8 | 백엔드가 응답하지 않는다. 제출 전 503과 서버가 주문을 받은 뒤 응답만 유실된 경우를 각각 재현한다. | 원시 오류가 보인다. 이미 접수한 주문이 실패로 표시되거나 같은 거래를 다시 보낸다. |
| G9 | 같은 지갑으로 두 탭을 열어 같은 주문을 본다 | 상태가 서로 다르게 고정된다 |
| G10 | Details 대화상자를 연 채로 결과가 바뀐다 | 이전 결과가 남는다 |

- **고치는 기준:** 원시 오류 코드는 영어 안내 문장으로 바꾼다(`preorderError` 확장). 중복 제출은 버튼 비활성화와 서버 멱등성 둘 다 확인한다(서버 쪽 멱등 테스트는 이미 있다: `workspace.spec.cjs`의 "idempotent duplicate"). 진행 상태는 A의 `localStorage`로 복원한다.
- **e2e:** 고친 후보마다 테스트 1개. 문제가 없었던 후보도 재현 테스트를 남기면 좋지만 필수는 아니다.

### H. AI 설명에 출처와 모니터링 판단을 함께 보여준다

- **지금 상태:** `AgentNote`는 이미 출처와 설명 또는 대기 이유를 표시한다. 모니터링의 구체적인 제안(`action`)은 화면에 전달되지 않는다. `DRAFT_APPLIED` 추적 ID와 서명·등록 뒤 주문 ID를 연결하는 기록도 없다.
- **바꿀 것:** 모니터링 제안을 실행 상태와 구분해 한국어로 표시한다. 체결·취소 상태와 수량은 서버의 주문·영수증을 기준으로 둔다. 조회 중 주문 상태가 바뀌면 늦은 응답이 새 상태 안내를 덮지 않게 한다. 초안 추적 ID, 사용자의 적용·수정·거절, 검증된 주문 ID와 최종 결과를 연결한다. 양식에 채운 사실과 실제 주문 서명·집행의 결과를 각각 남긴다.
- **e2e:** 고정된 모델 응답으로 출처와 제안 표시를 확인한다. 실제 주문 API까지 이어지는 시험에서 초안 적용 후 편집·서명한 주문과 거절한 초안을 각각 따라간다. 모니터링 응답을 지연시키는 동안 주문이 체결되면 이전 대기 안내가 나타나지 않아야 한다.

### I. 기관 모의 견적과 일회성 정산을 검증할 수 있게 한다

- **지금 상태:** 기관 탭은 `preorder`를 항상 참으로 둔다. 따라서 제출은 모의 조건부 주문으로 가고 `Final settlement` 선택기는 숨겨진다(`DualMarket.tsx:258–259, 541–542, 715–719, 1151–1185`). 현재 Git의 공개 테스트넷 정산 기록은 CLI 실행이다.
- **바꿀 것:** 기존 기관 탭에서 모의 조건부 주문과 승인받은 일회성 정산 진입을 구분한다. 정산 경로를 열 때 실행기가 지원하는 자산쌍·방향·수량만 선택할 수 있게 하고 승인 절차를 유지한다. 견적·수락은 모의임을 표시하고, 영수증으로 확인한 Local EVM 또는 HSK 테스트넷 정산은 네트워크·해시·확정 수량과 함께 표시한다.
- **모의 RFQ:** 기존 견적으로 충분하면 신규 요청 0건, 직접 매칭 8,000개와 잔량 2,000개이면 승인된 최대 두 곳에 잔량만 한 번씩, 모두 무응답이면 추가 발송 없이 보류한다. 요청 횟수와 주문 잔량을 구분해 표시한다. 각 수신자에게 보내는 잔량을 합산해 실제 주문 잔량처럼 표시하지 않는다. 권한 있는 주문의 기록과 화면을 대조하며 외부 공개 응답에는 원본 주문을 추가하지 않는다.
- **검사:** 위 세 모의 RFQ 상황을 화면과 요청 기록으로 대조한다. 같은 요청에 서로 경쟁하는 일부 수량 응답 두 건은 자동으로 합쳐진 확정 물량처럼 표시하지 않는다. 합산 허용 여부는 서로 독립된 확정 견적인지와 승인된 체결 조건을 확인한 뒤 판정한다. `make test-institution-ui`로 동일 버전의 기관 화면에서 Local EVM 정산을 시작하고 실행 영수증·잔액까지 확인한다. 일반 `make test`는 이 경로를 실행하지 않는다. 공개 테스트넷 시연 증거로는 Git에 기록된 영수증을 사용할 수 있다.

## 4. 완료 판정과 보고

- **완료 조건:**
  1. `cd frontend && npx playwright test visibility` 통과
  2. `.runtime/venv/bin/python -m pytest -q backend/tests/test_visibility_api.py` 통과
  3. `make test` 전체 통과(기존 e2e `dual-market.spec.cjs`, `workspace.spec.cjs`, `agent-assist.spec.cjs` 포함)
  4. 같은 코드 버전에서 `make test-institution-ui`와 모의 RFQ 증거를 남긴다. 개인 주문의 화면·API·영수증은 같은 주문 ID로 대조한다. 팀원 재실행을 위해 입력, 명령, 환경, 기대 결과를 남긴다.
- **새 테스트 검증:** 새 테스트는 `git stash`로 수정 전 상태를 만들어 실패하는 것을 한 번 확인한다.
- **보고 형식:**
  - 항목 A~I마다 바꾼 파일과 함수
  - 추가한 테스트 이름과 수정 전·후 실행 결과 마지막 줄
  - 바뀐 화면 문구(이전 → 이후)
  - G 후보별 "문제 있음, 고침 / 문제 없음 / 재현 못 함"
  - 확인하지 못한 것
- **검토:** 구현이 끝나면 리뷰어가 e2e로 흐름을 직접 따라가며 확인한다. 리뷰어는 개인 주문 넣기, 기다림, 체결 또는 만료, 탭을 닫고 다시 열기, 취소 순서와, 기관 주문, 테스트넷 정산 결과 확인 순서를 따라간다.

## 5. 이번 범위가 아닌 것

- **매도자·매수자 이득 배분 표시:** 화면에 표시하지 않는다.
- **실제 기관 연동:** 실제 HTP RFQ와 하드웨어 TEE 원격 증명은 이번 시연 범위 밖이다. 기존 화면에서 모의 주문과 체인 정산의 환경을 확인할 수 있게 한다.
- **새 페이지와 디자인:** 새 페이지, 사이드바, 색상, 폰트, 디자인 체계 변경은 하지 않는다.
- **콘솔 화면:** 숨겨진 콘솔 화면(`#Trade`, `#Orderbook` 등)은 고치지 않는다. B의 취소 구현을 참고할 때만 읽는다.
