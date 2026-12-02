# HSK Dual-Market 인계 (Claude 세션, 2026-12-02 16:20 중단)

사용자 지시로 작업을 멈췄다. 이 문서와 같은 폴더의 기준·설계·검토 기록이 인계 전부다. "확인"은 Claude가 직접 돌리거나 코드에서 본 것, "보고"는 하위 에이전트나 Codex가 말한 것이다.

## 1. 한눈에

- GitHub main은 팀원 YUJIN의 최종 제출본 `31f3226`이다(12-02 02:40~11:52, 커밋 14개). 우리 완료 작업은 main에 들어가 있지 않았다.
- 오늘 main 기준으로 우리 완료 작업을 옮기고 main 결함을 고치는 브랜치 두 개를 만들었다: `claude/port-retail`(커밋 5), `claude/port-inst`(커밋 6). main에는 합치지 않았다.
- 테스트넷 배포: 기관만 11-30에 `claude/institutional-fixes`(72fc440) 코드로 배포·정산 1건(확인). 개인과 main 코드는 테스트넷 배포 없음(확인).
- 남은 일: 개인 R5~R7, 기관 I4·I5, 두 브랜치 통합과 전체 재검증, 대화형 입력 구현, OpenAI 실제 호출 확인, 검토, PR.

## 2. 오늘 사용자 결정 (2026-12-02)

1. GitHub main 기준으로 작업한다. 우리 쪽 완료 작업 중 main에 없는 것만 옮긴다. 하다 만 작업(inst-flow F1~F5, 개인 A1~A3 미커밋)은 옮기지 않는다.
2. 겹치는 부분은 `ACCEPTANCE-CRITERIA.md` A의 1~6 기준으로 "더 나은 쪽"을 고른다. 결정 자체가 다르면 사용자에게 묻는다.
3. 개인 수수료: main 원칙(운영자 원가 + 최소 이익을 회수, 균등 분배, 못 채우면 매칭 안 함) 유지. 목업 원가는 실측값, 실제 실행 원가는 견적 시점 추정(서명 예산 상한). 우리 쪽 3% 상한·최소 수수료 1은 가져오지 않는다. 비례 분배는 하지 않는다.
4. 기관 정산 권한: 안전성이 높은 v3(기관 키로 EIP-712 위임 서명, 계약이 서명·만료·허용 상대·지정가·수량·의도 재사용을 강제)로 바꾼다. main의 합성 정산 지갑 방식 대체.
5. 대화형 입력: 기존 화면·주문·서명 흐름은 바꾸지 않고 대화창 컴포넌트를 추가만 한다. 기능은 "중간에 조건 바꾸기"와 "이유 알려주기" 두 가지. 개인 주문 폼과 기관 Orders 탭에 같은 대화창을 붙인다. 설계: `LLM-CHAT-ORDER-DESIGN.md`.
6. 입력 문장의 외부 모델 전송은 데모 범위에서 허용한다.
7. LLM 제공자는 OpenAI 하나로 통일한다(기존 AI 검토 세 곳과 대화창 모두). Gemini·Ollama 자동 전환은 넣지 않는다. 실패하면 규칙만으로 답한다. 토큰 최적화를 잘 할 것(설계안 4절).
8. 작업 분담: 코드 작성은 Codex, WSL에서의 실행·테스트·통합·검증은 Claude. 기존 UI·컴포넌트는 임의로 건드리지 않는다.
9. 검토는 독립 검토로 한다(상대 모델에 내 판단을 넘기지 않는다).

## 3. 브랜치와 작업 공간

| 브랜치 | 기준 | 커밋 | WSL 작업 공간 | Windows 작업 공간(Codex용) |
|---|---|---|---|---|
| `claude/port-retail` | main 31f3226 | d350459, ae71a1a, 6767da3, 145c3b6, 7c8809c | `~/hsk-wt/verify-retail` | `work/hsk-port-retail` |
| `claude/port-inst` | main 31f3226 | cef1a7c, 9d31283, dcb9325, e633fc5, cde064b, f3643df | `~/hsk-wt/verify-inst` | `work/hsk-port-inst` |
| `claude/handoff-2026-12-02` | main 31f3226 | 이 문서 | | `work/hsk-handoff` |

`work/` = `C:\Users\parks\Documents\Codex\2026-11-28\thread-01a21b55-7cd0-73f2-b545-f86032e2700c\work`. WSL 쪽 저장소 원본은 `~/hsk`.

### 커밋 내용

개인(`claude/port-retail`)

| 커밋 | 내용 | 검증 |
|---|---|---|
| d350459 R1 | 목업 운영자 원가 = 실측 정산비 38,648 µUSDT(`backend/fixtures/retail-measured-costs.json`, 메인넷 포크 블록 30,592,078). 거래자 l1/l2/settlement 0(이중 부과 제거), 첫 승인 1,880 µUSDT 별도 항목(`allowanceApproved` 플래그). DEX 기준 = QuoterV2 gasEstimate 74,522 gas = 3,022 µUSDT(라우터·L1 제외 하한). 실제 실행 원가 = 견적 시점 추정(`settlement_cost_wei`), 서명 예산 초과 시 `GAS_BUDGET_EXCEEDED`. | 보고: 수정 전 6+3 실패, 후 통과 |
| ae71a1a R2 | 온체인 취소 `cancelAsExecutor`, CANCEL_PENDING 기록 후 전송, 워커 대조, 오래된 결과 무시, CANCEL_FAILED는 정산 막지 않음, 되돌려진 취소는 OPEN(체인 `isOrderCancelled` 확인, `fork.py:60,108`) | 보고: main은 취소 후에도 정산 가능, 후 계약에서 취소 확인 |
| 6767da3 R3 | 재생 증거의 매도·매수 방향 검사 | 보고: 2 실패 후 4 통과 |
| 145c3b6 R4 D1/D2 | 결과 API가 실제 모드 표시, 목업 체결 "Mock fill"·"Filled (mock)", 대기 주문 "Pending" | 보고: 3 실패 후 통과 |
| 7c8809c R4 D3 | 서명 1회, 전송 전 저장, 응답 유실 시 같은 바이트만 재전송(`frontend/src/signedPayload.ts`) | 보고: 모듈 테스트만. 실제 화면 응답 유실 재현 없음 |

기관(`claude/port-inst`)

| 커밋 | 내용 | 검증 |
|---|---|---|
| cef1a7c D1 | 정산 시작 실패 시 주문장 수량 복원, 체인에 기록 없을 때만 relay 측면 반환 | 보고: 2 실패 후 통과. 롤백 범위는 Claude가 코드로 확인 |
| 9d31283 D5 | 목업 정산 문구를 "Mock-ledger settlement recorded locally..."로 | 보고: e2e 실패 후 통과 |
| dcb9325 D3 | `verify-institution.cjs` 기대 문구를 화면의 "Partially matched"로 | 확인: `make test-institution-ui` 통과 |
| e633fc5 I2 | 배포·정산 중단 복구(`backend/app/institutional/deployment.py`), 서명 바이트 저장 후 전송, 같은 바이트 재전송 | 보고: 중단 지점 6곳 테스트 통과. main 쪽 실패는 일부 추론 |
| cde064b I1 | v3 `InstitutionalSettlement.sol`(72fc440과 바이트 동일), `MandateEnforcement.t.sol` 5개, v2 공격 미러 스크립트, 백엔드·CLI v3 연결, `privateOrder.ts`에 `signSettlementMandate` 추가, `EXECUTION.md` 권한 문단 갱신 | 보고: 공격 4종 v2에서 정산됨, v3에서 거절. 런타임이 테스트넷 코드와 일치(dc8a2e19…b032) |
| f3643df I3 | 사전 주문 키를 DB 폴더 밖으로, 옛 키 이전 | 보고: 3 실패 후 통과 |

## 4. Claude가 직접 돌린 검사 (16:0x~16:19)

| 항목 | main 기준 | port-retail | port-inst |
|---|---|---|---|
| pytest backend/tests | 153 passed | 185 passed | 167 passed |
| forge test | (role_tests 26) | 스위트 전부 ok | 39 passed, 1 skipped |
| npm run build | 통과 | 통과 | 통과 |
| npm test (Playwright) | 25 passed | 27 passed | 25 passed |
| make test-institution-ui | 실패(문구 불일치) | 안 돌림 | 통과 |
| make institution-local | Confirmed | 안 돌림 | Confirmed, balancesReconciled true |
| scripts/integration/role_tests.py | 통과(검증 단계 기록) | **실패**: 복사본에서 pytest 비영(0 아님) 종료. 원인 미진단(아래 6-1) | 안 돌림 |
| fork.py / settlement_fork.py | 통과 | 통과 / 통과 | 안 돌림 |
| role_tests.py --fork | 2 passed | 2 passed | 안 돌림 |
| make test-authorized-fork | | 환경 실패: 설치된 anvil 1.5.1에 `--fork-state-by-number` 없음 | |

두 브랜치를 합친 상태에서는 아직 아무것도 돌리지 않았다.

## 5. 테스트넷 사실 (확인)

- 기관: 계약 `0xa38805EF6a8B43123DE7b1F9DC6aD7A99FC9EF4b`(체인 133), 배포 tx `0xe892ca7dcec3caa86f8abc05144cbbc1d9b5782831c72c00e3d048a7f969606e`(블록 36,430,972), 정산 tx `0xb67ca2699f27cdd75376c04f10427541e5b715f94a9b83074e25531121dca1ac`(블록 36,431,008, status 1). 비밀이 아닌 기록: `~/hsk-wt/institutional/.runtime/institution-testnet/deployment.json`, `submission.json`(같은 폴더의 `institution.json`, `operator.json`, `*.password`는 비밀).
- 개인: 포크 기록 주소 `0x3a7d1ee2…`는 공개 테스트넷에 코드 없음.
- main 메인넷 배포 기록 tx `0x102ab19f…`는 공개 체인에 없음(포크 전용).
- main 개인 거래는 테스트넷에서 안 돈다: `HSK_NETWORK=TESTNET`이면 `CHAIN_SPECIFIC_MARKET_REQUIRED`(`backend/app/network.py:26-27`), 개인 라우터는 MAINNET/MAINNET_FORK/MOCK만(`api/main.py:94-95`), 화면 견적은 177·서명은 31337.

## 6. 하다 만 작업

1. **port-retail `role_tests.py` 실패 원인 진단**: 직접 pytest는 185 통과인데 `role_tests.py`가 만든 복사본(stage)에서 pytest가 실패한다. R1이 추가한 `backend/fixtures/retail-measured-costs.json`이나 `reports/dual-market/retail-authorized-fork.json`이 복사 대상에서 빠졌을 가능성이 있다(미확인). `scripts/integration/role_tests.py`의 복사 목록부터 볼 것.
2. **기존 UI 수정 처리(사용자 답 대기)**: 반영 작업 중 기존 화면 파일이 바뀌었다. 사용자는 "기존 UI는 건드리지 말 것"을 지시했고, 아래를 그대로 둘지 되돌릴지 아직 답이 없다. Claude 추천: D1·D3·D5(돈 흐름 표시·이중 주문 방지)는 유지.
   - `LocalOrder.tsx` 기본값: 최대 비용 0.02→0.05, 최대 서비스 수수료 0→0.05(목업 원가가 0이 아니어서 기존 기본값으로는 체결 불가)
   - `Preorders.tsx`: "Filled (mock)", 취소 대기·실패 표시
   - `DualMarket.tsx`: Pending 계속 조회, 새로고침 시 저장한 서명 재전송
   - `forkOrder.ts` + 새 `signedPayload.ts`
   - `InstitutionalTrading.tsx`: 목업 정산 문구
3. **Codex 구현 환경**: Windows Codex는 WSL 경로(`\\wsl.localhost\...`)에 쓰기·실행이 안 된다(확인). Windows 작업 공간 `work/hsk-port-retail`, `work/hsk-port-inst`에서는 쓰기·실행이 된다(확인). 흐름: Codex가 Windows 작업 공간에서 고치고 커밋 → WSL에서 `git fetch /mnt/c/.../work/hsk-smart-execution-current claude/port-*` 또는 Windows 저장소에서 push한 브랜치를 받아 Claude가 테스트. WSL의 `~/.local/node`로는 Windows용 Codex 설치본이 실행되지 않는다.

## 7. 해야 할 작업 (순서대로)

| # | 작업 | 담당 | 내용과 완료 조건 |
|---|---|---|---|
| 1 | 6-1 role_tests 실패 해결 | Codex 수정, Claude 확인 | 수정 전 실패·후 통과 |
| 2 | 6-2 기존 UI 수정 처리 | 사용자 결정 후 | |
| 3 | 개인 R5 | Codex | `backend/app/execution/authorized.py:400-418`은 전송 전에 txHash와 plan만 기록하고 서명 바이트는 저장하지 않는다(확인). 서명 바이트를 기록에 저장하고, 재시작 시 체인 확인 후 같은 바이트 재전송 또는 "미제출" 상태로. 새로 서명 금지. 가짜 w3로 기록 직후 중단 테스트 |
| 4 | 개인 R6 | Codex | 같은 주문의 부분 체결마다 첫 승인 비용을 다시 매기지 않음. DEX 라우터 승인과 정산 계약 승인 구분(목업 플래그, 포크·실행은 allowance 조회). API 상세에 "이번 거래 비용 / 첫 사용 준비 비용 / 기존 승인 재사용" 구분. 화면은 건드리지 않음 |
| 5 | 개인 R7 | Codex | 65b1978·a515254의 체인 133 시장·배포 검증(`admit_market`: USDT·풀을 settlement.json 또는 `HSK_TESTNET_USDT/POOL`과 대조, 운영자·코드 해시 확인 후 페어 등록). 배포·전송 없음. 177 경로 변경 없음. `register_pair`는 R2에서 이미 들어옴 |
| 6 | 기관 I4 | Codex | 72fc440의 제안서 경로 비교표(자산 X: B+C 998,600 대 D 996,000, `routeComparison`)와 테스트 `test_proposal_case_reproduces_route_comparison`, `test_proposal_scenario_rejects_other_pairs`. 잔량 외부 요청(RFQ)은 넣지 않음 |
| 7 | 기관 I5 | Claude | 런타임 일치를 직접 다시 확인한 뒤 `reports/dual-market/institution-testnet-evidence.json`(체인, 계약, 배포·정산 tx와 블록, codeHash, 원본 커밋 72fc440과 반영 커밋 cde064b, 확인 방법)과 문서 한 문단. 읽기 전용 RPC로 값 재확인 |
| 8 | 통합 브랜치 | Claude | port-retail + port-inst를 한 브랜치로(공유 파일: `api/main.py`, `Makefile`, `dual-market.spec.cjs`, `Preorders.tsx`, `dual.css`, `EXECUTION.md` 충돌 확인). pytest, forge, build, npm test, test-institution-ui, institution-local, role_tests, fork 3종 |
| 9 | 인수 검증 | Claude | 개인 시나리오 1·2·4(직접+DEX 분할, 경로 없음, 응답 유실), 기관 3(잔량), 기관 정산을 통합본에서. 통과·실패·미확인 표 |
| 10 | 대화형 입력 백엔드 | Codex | 설계안 3·4절: 메시지 구분, 초안(OpenAI, 엄격 JSON, 검토용 `Summary`와 별도 형식), 비교 모듈(같음·새 값·충돌, 강화·완화), 이유 설명(서버 사실 템플릿 + 모델 다듬기, 숫자 검사), 토큰 최적화 8항목. 우리 `c341bdd`의 입력 해석 보호 규칙(규칙 우선 화이트리스트, 부분 해석 미확정)과 전체 시간 제한만 옮김. main 정규식 오독("2만개"→2, "1.5시간"→5) 막기 |
| 11 | 대화형 입력 화면 | Codex | 새 대화창 컴포넌트 1개를 개인 주문 폼 옆과 기관 Orders 탭에. 기존 파일은 붙이는 줄과 입력값 전달만. "현재→제안" 카드, 충돌 선택, 모호하면 질문, 미지원은 "적용 안 됨", 확인 시 입력칸만 채움 |
| 12 | 대화형 입력 검증 | Claude | 설계안 7절과 `ACCEPTANCE-CRITERIA.md` C. 기존 e2e 그대로 통과 |
| 13 | OpenAI 실제 호출 확인 | 사용자 키 입력 후 Claude | `.env`에 `LLM_PROVIDER=openai`, `LLM_MODEL`, `OPENAI_API_KEY`(사용자가 직접). 기존 검토 세 곳(`api/main.py:100`, `institutional/service.py:130,138`)과 대화창 각 1회. 토큰 수 기록. main은 로컬 Qwen3로만 실제 검증됐다 |
| 14 | 검토 | Codex 독립 검토 + 레드/블루 | 통합본 대상 |
| 15 | push·PR | 사용자 승인 후 | main으로 PR. 머지는 사용자 |
| 이후 | 이전 인계(`HANDOFF-CLAUDE-2026-12-02.md`)의 7~10 | | 브랜치 정리(삭제 목록 승인 후), 포크 리허설, 테스트넷 전송(별도 승인). 개인 테스트넷 시연은 R7 외에 체인 133 시장 설정·배포가 더 필요 |

## 8. 미결·주의

- R1 부수 효과: 목업 수수료가 0이 아니게 되어 e2e 기대 수치가 바뀜(1000 WHSK +0.38842→+0.34635 등). 목업 `verification 40`, `margin 10` 상수는 실측 대응이 없어 그대로(실제 실행은 0).
- R4 D3는 실제 화면에서 응답 유실 재현 테스트가 없다.
- v3: 브라우저 거래 화면은 아직 위임 서명을 보내지 않는다. CLI·API·헬퍼만 v3. `test_institutional_mandate.py`의 main 쪽 실패는 추론.
- I2 main 쪽 "멈춤" 재현은 기록 파일을 미리 만들어 흉내 낸 것(추론 포함).
- DEX 기준 3,022 µUSDT는 하한.
- main 문서는 `compose.gateway.yml`을 언급하지만 파일이 없다(Codex 보고).
- 미사용 함수 후보: `backend/app/institutional/markets.py:62` `is_official_limit_pair`(테스트만 사용, Codex 보고). 이번 범위 아님.
- 수수료 측정 블로그용 메모: c4dbf7f 측정은 채택하지 않은 우리 수수료 방식 기준이다.

## 9. 검토 기록

- Codex 독립 검토 1라운드(Q1~Q4): `reviews/codex-r0.txt`
- 2라운드(Claude 레드 4건, Codex가 모두 수용): `reviews/codex-r2.txt`
- LLM·테스트넷 독립 검토: `reviews/codex-llm.txt`
- 확정 사항: 목업 체결 표시 결함 인정, 자산 X 비교표는 옮김(잔량 RFQ 제외), 기관 권한은 사용자 결정 사항(→ v3 선택), LLM 초안은 main `Chat` 위에 재구현.

## 10. 환경 메모

- WSL Ubuntu. node: `export PATH=$HOME/.local/node/bin:$PATH`. foundry: `~/.foundry/bin`(1.5.1).
- `make setup`은 `python3.12-venv` 없어서 실패. venv는 `uv venv --python 3.12 .runtime/venv && uv pip install -r backend/requirements.txt`.
- 포트 쓰는 검사는 `flock /tmp/hsk-e2e.lock <명령>`으로 하나씩(Playwright 포트 5188 고정).
- Git Bash에서 WSL 명령은 스크립트 파일로: `MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu -- bash /mnt/c/.../script.sh`.
- Codex: `codex exec ... < /dev/null`, 첫 줄 `[COUNTERPART-REVIEW led-by=Claude] Do not call Claude, Codex, or any other agent or subagent.` 네트워크 오류(`workspace routing discovery failed`)가 나면 한 번 재시도.
- 저장소 루트의 미추적 파일(`FRONTEND-GUIDE.md`, `HANDOFF-CLAUDE-2026-12-01*.md`, `HANDOFF-CLAUDE-2026-12-02.md`, `INSTITUTIONAL-MATCHING-GUIDE.md`, `REVIEW-REDBLUE-2026-12-01.md`)은 Windows 작업 폴더에만 있고 커밋하지 않았다.
