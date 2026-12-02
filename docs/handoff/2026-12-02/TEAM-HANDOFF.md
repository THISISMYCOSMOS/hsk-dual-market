# HSK Dual-Market 팀 인계 (2026-12-02 16:50 기준)

이 문서가 오늘 작업의 기준 인계문이다. 같은 폴더의 `HANDOFF.md`(16:20 Claude 중단 시점), `ACCEPTANCE-CRITERIA.md`(기준), `LLM-CHAT-ORDER-DESIGN.md`(대화창 설계), `reviews/`(Codex 검토 기록)를 함께 본다. 다른 곳에 `TEAM-HANDOFF.md`가 또 생기면 이 문서와 대조해 합칠 것.

## 1. 한 줄 요약

GitHub main(`31f3226`, YUJIN 최종 제출본)을 기준으로 우리 완료 작업을 옮기고 결함을 고친 브랜치가 있고, 그 위에 Codex가 남은 작업을 하다가 **미완성 상태로 커밋·push**했다. main에는 아무것도 합치지 않았다.

## 2. 브랜치 지도 (전부 push됨)

저장소: `https://github.com/THISISMYCOSMOS/hsk-dual-market` (옛 주소 `.../hsk.git`도 리다이렉트됨)

| 브랜치 | 기준 | 끝 커밋 | 상태 | 내용 |
|---|---|---|---|---|
| `main` | | `31f3226` | 손대지 않음 | YUJIN 최종 제출본 |
| `claude/port-retail` | main | `7c8809c` | 완료, Claude 검사 | 개인 R1~R4 (5커밋) |
| `claude/port-inst` | main | `f3643df` | 완료, Claude 검사 | 기관 D1·D5·D3·I2·I1(v3)·I3 (6커밋) |
| `claude/handoff-2026-12-02` | main | 이 문서 | 문서 | 인계·기준·설계·검토 기록 |
| `codex/integrated-20261202` | port-retail + port-inst 병합(`8ac52e6`) | `8f5fe21` | **미완성** | I5 테스트넷 증거 JSON, `EXECUTION.md` 문단, `LocalOrder.tsx` 기본값을 main 값으로 되돌림 |
| `codex/retail-remaining-20261202` | `claude/port-retail` | `e8c68c0` | **미완성** | R5·R6·R7, `role_tests.py` 수정 |
| `codex/institution-remaining-20261202` | `claude/port-inst` | `2f0feb5` | **미완성** | I4 테스트만 있고 구현 없음 |
| `codex/chat-local-20261202` | **main** (통합 브랜치 아님) | `24bcae4` | **미완성** | 대화창 백엔드·화면 |

### 합치는 순서 (이 순서를 지킬 것)

1. `codex/retail-remaining-20261202`를 마무리한 뒤 `codex/integrated-20261202`에 병합.
2. `codex/institution-remaining-20261202`를 마무리한 뒤 같은 통합 브랜치에 병합.
3. `codex/chat-local-20261202`는 main에서 시작했으므로 **통합 브랜치 위로 옮긴다**(rebase 또는 병합). 충돌 예상 파일: `backend/app/api/main.py`, `backend/app/agent/orchestrator.py`, `frontend/src/LocalOrder.tsx`, `frontend/src/DualMarket.tsx`.
4. 통합 브랜치에서 전체 검사(6절) 후 main으로 PR. 머지는 사용자 승인.

새 작업은 반드시 통합 브랜치에서 별도 브랜치를 따서 한다. main에서 바로 따지 않는다.

## 3. 합의된 결정 (2026-12-02, 사용자 확정)

| # | 결정 |
|---|---|
| 1 | GitHub main 기준. 우리 쪽은 **완료된** 작업만 옮긴다. 하다 만 작업(inst-flow F1~F5, 개인 A1~A3 미커밋)은 옮기지 않는다 |
| 2 | 겹치면 `ACCEPTANCE-CRITERIA.md` A의 1~6 순서로 판정(1 돈 흐름 안전 > 2 명세·결정 > 3 증거 수준 > 4 의미 있는 테스트 > 5 main 정합 > 6 비기면 main). 결정 자체가 다르면 사용자에게 묻는다 |
| 3 | 개인 수수료: **main 원칙 유지**(운영자 원가 + 최소 이익만큼 받고 균등 분배, 절감액으로 못 채우면 매칭 안 함). 목업 원가는 실측값, 실제 실행 원가는 견적 시점 추정(서명 예산이 상한). 우리 쪽 3% 상한·최소 수수료 1 µUSDT는 쓰지 않음. 비례 분배 안 함 |
| 4 | 기관 정산 권한: **v3**(기관 키로 EIP-712 위임 서명, 계약이 서명·만료·허용 상대·지정가·수량·의도 재사용 강제). main의 합성 정산 지갑 방식 대체 |
| 5 | 대화창: 기존 화면·주문·서명 흐름은 그대로, **새 컴포넌트만 추가**. 기능은 "조건 바꾸기"와 "이유 알려주기" 두 개. 개인 주문 폼과 기관 주문 입력에 같은 컴포넌트. 기존 파일은 붙이는 줄과 입력값 전달만 바꾼다 |
| 6 | 입력 문장의 외부 모델 전송은 데모 범위에서 허용 |
| 7 | LLM은 **OpenAI 하나로 통일**(기존 AI 검토 세 곳 + 대화창). Gemini·Ollama 자동 전환 없음. 실패하면 규칙만으로 답한다. 토큰 최적화 8항목(설계안 4절) |
| 8 | 기존 UI·컴포넌트는 임의로 건드리지 않는다 |
| 9 | 검토는 독립 검토(상대 모델에 내 판단을 넘기지 않음) |
| 10 | 테스트넷·메인넷 전송은 별도 승인 전까지 하지 않는다 |

## 4. 완료된 것 (claude/port-* 브랜치, Claude가 직접 검사)

### 개인 `claude/port-retail`

- R1 `d350459`: 목업 운영자 원가 = 실측 정산비 38,648 µUSDT(메인넷 포크 블록 30,592,078, `backend/fixtures/retail-measured-costs.json`). 거래자 l1/l2/settlement 0(이중 부과 제거). 첫 승인 1,880 µUSDT 별도 항목. DEX 기준 3,022 µUSDT(QuoterV2 gasEstimate, 하한). 실제 실행 원가는 `settlement_cost_wei`로 추정, 예산 초과 시 `GAS_BUDGET_EXCEEDED`.
- R2 `ae71a1a`: 온체인 취소 `cancelAsExecutor`, CANCEL_PENDING 기록 후 전송, 워커 대조.
- R3 `6767da3`: 재생 증거 방향 검사.
- R4 `145c3b6`: 결과 API 실제 모드 표시, 목업 체결 "Mock fill"/"Filled (mock)", 대기 주문 "Pending".
- R4 `7c8809c`: 서명 1회, 전송 전 저장, 같은 바이트만 재전송(`frontend/src/signedPayload.ts`).
- 검사: pytest 185, npm test 27, build 통과, fork.py·settlement_fork.py·`role_tests.py --fork` 통과. `role_tests.py`는 실패(복사본에 fixture 누락, 아래 5-1에서 Codex가 수정 중).

### 기관 `claude/port-inst`

- `cef1a7c` 정산 시작 실패 시 주문장 수량 복원.
- `9d31283` 목업 정산 문구 "Mock-ledger settlement recorded locally".
- `dcb9325` `make test-institution-ui` 기대 문구 수정.
- `e633fc5` 배포·정산 중단 복구, 서명 바이트 저장 후 같은 바이트 재전송.
- `cde064b` v3 정산 계약(72fc440과 바이트 동일, 테스트넷 런타임과 일치 보고), 공격 4종 v2 통과·v3 거절 테스트.
- `f3643df` 사전 주문 키 DB 폴더 밖으로.
- 검사: pytest 167, forge 39 통과 1 건너뜀, npm test 25, build, `make test-institution-ui` 통과, `make institution-local` Confirmed.

## 5. 미완성 (codex/* 브랜치) — 이어서 할 것

### 5-1. `codex/retail-remaining-20261202`
- `role_tests.py`: 복사본에 `shared/abi/QuoterV2-177.json`, `reports/dual-market/retail-authorized-fork.json` 복사 추가. Codex 기록상 이 수정만 했을 때 185 통과.
- R5 `test_authorized_recovery.py` + `authorized.py` 수정: 기록 후 전송 전 중단 복구, 대기·채굴·옛 기록 처리. **완료 여부 미확인**.
- R6 `test_approval_reuse.py` + `market.py`·`worker.py`: 같은 주문 부분 체결 시 승인 비용 재사용. **이 테스트가 수집 단계에서 오류**(Codex 마지막 기록). 고쳐야 함.
- R7 `test_testnet_market_admission.py`: 체인 133 시장 검증. **구현 완료 여부 미확인**.
- 할 일: 각 항목 수정 전 실패·수정 후 통과 확인, pytest 전체, role_tests.

### 5-2. `codex/institution-remaining-20261202`
- I4: `test_proposal_comparison.py`(경로 비교표, 격리) 테스트만 있음. **구현 없음**. 72fc440의 `demo.py` 비교표(자산 X: B+C 998,600 대 D 996,000)를 옮길 것. 잔량 외부 요청(RFQ)은 넣지 않음.

### 5-3. `codex/chat-local-20261202` (main 기준, 통합 브랜치로 옮겨야 함)
- 추가: `backend/app/agent/order_chat.py`(초안, 규칙 우선, 모델은 `configured()`로 OpenAI, 엄격 JSON, max_tokens 120, 한 번 호출), `order_compare.py`(현재값과 비교), `backend/tests/test_order_chat.py`(3개 통과 기록), `frontend/src/OrderChat.tsx`(38줄).
- 수정: `orchestrator.py`(`Chat`에 schema·max_tokens 인자), `api/main.py`(`POST /agent/order-chat`, 토큰을 `AI_CALL`에 기록), `LocalOrder.tsx` 5줄(개인 대화창 연결), `DualMarket.tsx` 8줄(기관 주문 입력에 연결).
- **빠진 것**: "이유 알려주기"(왜 미체결인지, 개인 `/agent/ask`, 기관 `/agent/review` 연결)가 아직 없음. 충돌 선택·완화 표시·모호하면 질문·미지원 "적용 안 됨" 화면 처리 확인 필요. 캐시(같은 입력 재호출 방지) 없음. 설계안 7절 합격 조건 전부 미검증.
- Codex가 테스트에 쓴 모델은 키 없는 로컬 llama-server(qwen2.5-3b)였다. 결정은 OpenAI이므로 키를 넣고 다시 확인.

### 5-4. `codex/integrated-20261202`
- I5: `reports/dual-market/institution-testnet-evidence.json`(체인 133, 계약 `0xa38805EF…`, 배포 tx `0xe892ca7d…` 블록 36,430,972, 정산 tx `0xb67ca269…` 블록 36,431,008, codeHash `0xdc8a2e19…b032`, runtimeMatches true, 원본 72fc440·반영 cde064b). `EXECUTION.md`에 확인 문단 추가.
- `LocalOrder.tsx` 기본값을 main 값(최대 비용 0.02, 최대 서비스 수수료 0)으로 되돌림. 기존 UI 유지 원칙에는 맞지만 **R1 이후 목업 수수료가 0이 아니라서 기본값 주문은 직접 매칭이 안 될 수 있다**. 통합 e2e로 확인하고, 깨지면 기본값을 유지할지 사용자에게 물을 것.
- Codex 기록: 병합 직후 pytest 193 통과 6 건너뜀.

## 6. 완료 조건 (통합 브랜치)

- 고친 것마다 수정 전 실패·후 통과.
- pytest, forge test, `npm run build`, `npm test`, `make test-institution-ui`, `make institution-local`, `scripts/integration/role_tests.py`, `fork.py`, `settlement_fork.py`, `role_tests.py --fork` 모두 통과.
- 인수 시나리오: 개인 1(직접 600 + DEX 400), 2(경로 없음, 대기와 종료 구분), 4(응답 유실, 이중 주문 없음), 기관 3(잔량), 기관 로컬 EVM 정산.
- 대화창: 설계안 7절 + `ACCEPTANCE-CRITERIA.md` C.
- OpenAI 키를 `.env`에 넣고(`LLM_PROVIDER=openai`, `LLM_MODEL`, `OPENAI_API_KEY`) 기존 검토 세 곳(`api/main.py:100`, `institutional/service.py:130,138`)과 대화창 실제 호출 각 1회, 토큰 수 기록.
- Codex 독립 검토 + 레드/블루 1회.

## 7. 아직 사용자 답이 없는 것

1. 반영 중 바뀐 기존 UI 파일(`Preorders.tsx` "Filled (mock)"·취소 상태, `DualMarket.tsx` Pending 조회·재전송, `forkOrder.ts`+`signedPayload.ts`, `InstitutionalTrading.tsx` 목업 문구)을 유지할지. Claude 추천: 돈 흐름 표시·이중 주문 방지라 유지.
2. `LocalOrder.tsx` 기본값(5-4).
3. 빈도·위험 성향·대상 자산 조절은 대응 기능이 없어 만들지 않는 것으로 둠.

## 8. 알아둘 사실

- 테스트넷: 기관만 11-30 배포·정산 1건(72fc440 코드, v3와 같은 바이트). 개인·main 코드는 테스트넷 배포 없음.
- main 개인 거래는 테스트넷에서 안 돈다(`network.py:26-27` `CHAIN_SPECIFIC_MARKET_REQUIRED`, 개인 라우터는 MAINNET/FORK/MOCK만). 개인 테스트넷 시연에는 R7 외에 시장 설정·배포가 더 필요.
- main LLM: OpenAI(주소 고정)와 Ollama(`127.0.0.1:11434` 고정)만. 실제 검증은 로컬 Qwen3뿐. `/agent/ask`는 모델을 안 쓴다. Compose는 LLM 환경변수를 넘기지 않는다.
- v3: 브라우저 거래 화면은 아직 위임 서명을 보내지 않는다(CLI·API·헬퍼만).
- `make test-authorized-fork`는 설치된 anvil 1.5.1에 `--fork-state-by-number`가 없어 실패(환경 문제).

## 9. 작업 환경

- 코드: WSL Ubuntu. node `~/.local/node/bin`, foundry `~/.foundry/bin`. venv는 `uv venv --python 3.12 .runtime/venv && uv pip install -r backend/requirements.txt`(`make setup`은 python3.12-venv 없어 실패).
- 포트 쓰는 검사는 `flock /tmp/hsk-e2e.lock <명령>`(Playwright 5188 고정).
- 작업 공간: WSL `~/hsk-wt/verify-retail`, `~/hsk-wt/verify-inst`(port 브랜치). Codex 작업 공간 `C:\Users\parks\Documents\Codex\2026-12-02\new-chat\work\{hsk-dual-market,hsk-retail,hsk-inst,hsk-chat}`. Windows Codex는 WSL 경로에 쓰기·실행이 안 된다.
- 비밀 파일(`.env`, `.runtime/**/institution.json`, `operator.json`, `*.password`)은 읽거나 커밋하지 않는다.
