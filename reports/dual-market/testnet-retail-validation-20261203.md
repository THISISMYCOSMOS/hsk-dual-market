# 통합 검증 결과 · 2026-12-03 KST

검증 출발점은 `claude/testnet-retail-deploy`의 `53b914d`이며, 비교 기준은 `ec054c5`입니다. 수정과 검증 기록은 `codex/testnet-retail-validation-20261203`에 담았습니다. 거래와 배포 검증에는 로컬 Anvil과 모의 원장을 사용했습니다. 공개 테스트넷 133 데모는 팀의 별도 작업입니다.

## 통합 회귀 테스트

| 실행 명령 | 실제 출력 및 집계 | 결과 |
| --- | --- | --- |
| `make test` | Vite 빌드 성공. Playwright `35 passed (52.4s)`. Solidity `40 tests passed, 0 failed, 0 skipped (40 total tests)`. pytest `260 passed, 2 warnings in 75.69s (0:01:15)`. | 종료 코드 0 |
| `cd frontend && npm test` (`make test`에서 실행) | `35 passed (52.4s)`, 실패 0건 | 통과 |
| `make test-fork` | `3 QuoterV2 responses`, `seven reconciliation cases`, `2 tests passed, 0 failed, 0 skipped (2 total tests)`. 3개 견적·7개 정산 시나리오·Solidity 2개 모두 통과. | 종료 코드 0 |
| `make test-authorized-fork` | `receiptStatus: 1`, `kind: HYBRID_MATCH`, 서명된 주문 2건의 체결 로그와 잔액 대사. 1건 통과, 0건 실패. | 종료 코드 0 |
| `make test-institution-ui` | `Unified institutional HSK/USD pending, fill, remainder and cancellation verified`. 브라우저 시나리오 1건 통과, 0건 실패. | 종료 코드 0 |
| `make institution-local` | `status: Confirmed`, `chainId: 31337`, `balancesReconciled: true`. 로컬 정산 1건 통과, 0건 실패. 승인 자산 사전 시뮬레이션도 `SIMULATED`. | 종료 코드 0 |

### 실패 비교와 수정 확인

| 확인 항목 | 수정 전 | `ec054c5` 비교 | 수정 후 |
| --- | --- | --- | --- |
| `DEX 빼고`를 이어 묻는 테스트 | `compare_execution_routes`가 없어 `KeyError`. 실제 스트림은 `respond_to_order_question`으로 응답. | 같은 입력이 같은 `KeyError`로 실패. | 후속 질문이 앞선 매도 수량과 조건을 유지하며 `allowDex=false` 적용. pytest 보호 테스트 및 실제 모델 스트림 통과. |
| 잔액과 목표에 필요한 지갑 증명 | 첫 `make test`의 Playwright `33 passed`, `2 failed`. 새 API 단언도 `needsWalletProof` 키가 없어 실패. | Playwright `35 passed (1.6m)`. 증명 요구가 적용되기 전 기준에서 두 대화 모두 통과. | 기존 두 Playwright 테스트 `2 passed (14.2s)`. 브라우저에서 서명하기 전 잔액이 비공개이고 증명 후 목표 부족액이 표시되는지 확인. |
| 격리 pytest의 테스트 파일 구성 | `config/network/mainnet.json` 없이 수집을 시작할 수 없음. 이 파일만 추가하자 `test_safe_polite_phrasing_uses_validated_rules`에서 `ModuleNotFoundError`가 발생해 `1 failed, 259 passed`. | `make test`는 네트워크 파일 누락으로 pytest 종료 코드 4. 네트워크 파일만 포함한 기준 격리 환경에서도 해당 벤치마크 테스트가 실패했고, 벤치마크 파일을 포함하자 `1 passed`. 체크아웃에서 직접 실행한 pytest는 `234 passed, 2 warnings in 53.64s`. | 두 파일을 격리 디렉터리에 포함. `260 passed, 2 warnings in 75.69s (0:01:15)`. |
| 인계에서 언급한 `test_agent_review.py::test_real_stdio_mcp` | 이 실행에서 재현되지 않음. | 짧은 임시 경로를 사용한 기준 pytest에서 통과. | 최종 pytest에서 통과. MCP 코드 변경 없음. |

로컬 환경에서 Playwright는 설치된 Chrome으로 실행했습니다. 기본 임시 경로로 직접 실행한 보조 pytest는 macOS에서 `AF_UNIX path too long`이 발생했습니다. 기준 출력은 `1 failed, 214 passed, 6 skipped, 13 errors`, 수정본 출력은 `7 failed, 240 passed, 13 errors`였습니다. 기준의 6건은 기관 계약 빌드 전이라 건너뛰었습니다. 위 표에는 계약 빌드 후 짧은 `--basetemp`로 재실행한 기준 결과와 짧은 임시 경로를 쓰는 `make test` 결과를 반영했습니다. 포크의 상류 RPC는 HashKey 메인넷 177의 블록 30,592,078을 읽는 데 사용했습니다. 기본 Solidity 검증은 `ForkTest`를 제외하며, 해당 포크 테스트 2건은 `make test-fork`에서 실행했습니다.

## 실제 Ollama 경로

`POST /agent/chat/stream`으로 질문했습니다. 거래 검토 모델은 `qwen3:1.7b`, 초안 추출 모델은 `qwen2.5:3b`였습니다. Ollama에서 모델과 병렬 요청을 각 1개로 제한했고, 로그에서 CPU 스레드 4개와 Apple Metal 사용을 확인했습니다. 초안 모델 요청 제한은 15초였습니다. 표의 전체 시간은 도구 선택과 서버 처리를 포함합니다.

| 질문 | `modelTools` | `plannerError` | 실제 실행·결과·출처 |
| --- | --- | --- | --- |
| “1,000 WHSK 매도 경로 비교해 줘.” | `[]` | `MODEL_TOOL_SELECTION_UNAVAILABLE` | 서버가 `compare_execution_routes` 실행. `AVAILABLE`, DEX 사용 가능, 비교 기준 80.673543 USDT. 모의 주문장이 비어 직접·혼합 적격 경로는 0개. 출처 `MOCK`, 블록 `1`. 전체 4.890초. |
| 이어서 “DEX 빼고” | `["compare_execution_routes"]` | `null` | 모델이 같은 도구 선택. `AVAILABLE`, 1,000 WHSK 유지, `DEX enabled = No`, 혼합 경로 `DEX disabled`. 동일 순액은 비교 기준으로 표시. 출처 `MOCK`, 블록 `1`. 전체 1.481초. |
| “1,000 WHSK를 최소 0.08 USDT 이상에 매도하는 주문 초안을 설정해 줘.” | `[]` | `MODEL_TOOL_SELECTION_UNAVAILABLE` | 서버가 `prepare_order` 실행. 명시 조건 파서가 1,000 WHSK와 0.08 USDT/WHSK를 반환. 응답의 시장 출처는 `[]`. 전체 3.658초. |
| “Draft a sell order for 1,000 WHSK, minimum price 0.08 USDT.” | `[]` | `MODEL_TOOL_SELECTION_UNAVAILABLE` | 서버가 `prepare_order` 실행. 명시 조건 파서가 1,000 WHSK와 0.08 USDT/WHSK를 반환. 응답의 시장 출처는 `[]`. 전체 1.320초. |
| “매도 주문 초안을 설정해 줘. 수량을 1250으로, 가격을 0.081로 조정해 주세요.” | `[]` | `MODEL_TOOL_SELECTION_UNAVAILABLE` | 서버가 `prepare_order` 선택 후 `qwen2.5:3b`가 조건 추출. 1,250 WHSK, 0.081 USDT/WHSK. 모델 호출 7.47초, 전체 12.279초. 응답의 시장 출처는 `[]`. |
| “Draft a sell order, quantity 1250 WHSK, with 0.081 USDT as the limit price.” | `[]` | `MODEL_TOOL_SELECTION_UNAVAILABLE` | 서버가 `prepare_order` 선택 후 `qwen2.5:3b`가 조건 추출. 1,250 WHSK, 0.081 USDT/WHSK. 모델 호출 6.84초, 전체 11.165초. 응답의 시장 출처는 `[]`. |

한국어·영어 초안은 각각 새 브라우저 세션에서 수량 250과 가격 0.079로 시작했습니다. 사용자가 `Confirm selected changes`를 클릭하기 전 주문과 체결은 각각 0건이었고, 클릭 후 주문창 수량과 가격은 입력한 값과 일치했습니다. 적용 후에도 주문과 체결은 각각 0건이었습니다.

추가 한국어 표현 “수량을 1250 WHSK로 정하고, 최저 지정가는 WHSK당 0.081 USDT로 적용해 매도 주문 초안을 설정해 줘.”는 `qwen2.5:3b`를 호출했지만 검증된 초안을 반환하지 못했습니다. 이때 주문·체결은 0건이었고 화면은 조건을 다시 묻는 응답을 표시했습니다. 다른 한국어 표현에서는 같은 수량과 가격을 모델이 추출했습니다. 개별 도구 이벤트, 출처 객체, Ollama HTTP 시간이 증거에 포함돼 있습니다. [Copilot·원장 JSON](testnet-retail-validation-20261203.json)

## 실행 시나리오

| 시나리오 | 입력 | 확인한 상태 및 잔액·원장 |
| --- | --- | --- |
| 개인 혼합 체결 | 즉시 매도 1,000 WHSK, 최저 총액 80 USDT. 지정 매수 600 WHSK, 최고 총액 49 USDT. | `HYBRID_MATCH`, 직접 600 + DEX 400 WHSK, 로컬 영수증 상태 1. 매도자 −1,000 WHSK / +80.697468 USDT, 직접 매수자 +600 WHSK / −48.501823 USDT. 잔액 대사 통과. |
| 개인 대기와 미체결 종료 | 상대 주문 없이 1,000 WHSK 매도, 최저가 0.079 USDT/WHSK, DEX 비허용. 지정가와 즉시 주문 각 1건. | 화면에서 각각 `Pending`과 `Unfilled`. 원장 상태는 `OPEN`과 `UNFILLED`. 주문 2건, 체결 0건. 즉시 주문 조회의 `Original route priced` 응답에는 실제 체결 없이 참고 견적만 있음. |
| 개인 응답 유실 후 재시도 | 매도 1,000 WHSK @ 0.079와 매수 1,000 WHSK @ 0.084. 첫 매도 등록이 성공한 다음 HTTP 응답 유실을 주입하고 체결 후 동일 서명·동일 바이트로 재시도. | 같은 주문 ID를 반환. 재시도 전후 주문 2건, outbox 2건, 실행 1건, 참가자 체결 행 2개로 동일. 두 행은 각 1,000 WHSK를 기록. |
| 기관 부분 체결 후 잔량 취소 | 모의 USD/HKD 원장에서 10 USD 매도 @ 7.8과 3 USD 매수 @ 7.9. | 3 USD @ 7.8로 체결하고 7 USD가 남음. 취소 후 `CANCELLED`, 호가에서 7 USD 제거, 기존 원장 체결 1행과 금액 23.4 HKD 유지. `make test-institution-ui`도 HSK/USD에서 100 매도, 50 체결, 50 잔량 취소를 확인. |

혼합 체결 로컬 트랜잭션 `0x0bc626eeae8e50970e6cd86ccc84277483f3badf80b35da51aa25f8d5bcf47d1`, 가스 991,839. 기관 로컬 스크립트 정산과 전체 원장 내역도 같은 파일에 있습니다. [Copilot·원장 JSON](testnet-retail-validation-20261203.json)
