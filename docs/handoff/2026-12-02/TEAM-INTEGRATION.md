# HSK Dual-Market 통합 인계

2026-12-02 KST · 작업 브랜치 `codex/team-integration-20261202`

GitHub `main` `31f3226`을 포함한 `origin/codex/integrated-20261202` `8f5fe21`에서 분기했다. 개인 `e8c68c0`, 기관 `2f0feb5`, 주문 대화창 `24bcae4` 순서로 반영했다. 기준 문서와 이전 진행 상황은 팀 인계 브랜치에 있다. [기준 인계문](https://github.com/THISISMYCOSMOS/hsk-dual-market/blob/claude/handoff-2026-12-02/docs/handoff/2026-12-02/TEAM-HANDOFF.md)

## 구현

- **개인 R5** · 최초 전송 전에 완성된 서명 바이트와 계획을 디스크에 원자적으로 기록한다. 재시작 시 영수증, 대기 트랜잭션, 노드에서 찾을 수 없는 트랜잭션을 구분한다. 노드에서 찾을 수 없으면 `UnsubmittedOrDropped`를 반환한다. 레거시 기록도 트랜잭션 해시로 확인할 수 있다.
- **개인 R6** · 목업은 확정된 같은 주문 ID의 부분 체결 기록을, 포크와 승인 CLI는 견적 블록의 정산 계약 allowance를 사용한다. 정산 승인 재사용은 DEX 라우터 비용과 별도로 처리한다. 견적 API의 `costSummary`가 이번 거래 비용, 준비 승인 비용, 정산 승인 재사용 여부를 제공한다.
- **개인 R7** · 체인 133 시장은 WHSK, USDT, 풀, 라우터, Quoter, 운영자와 실행 코드 해시가 일치할 때 등록한다. 빌드 후 `.runtime/venv/bin/python -m scripts.integration.check_retail_testnet <contract> <operator> <runtime_hash>`로 조회할 수 있다. USDT와 풀을 배포 기록에 입력하거나 `HSK_TESTNET_USDT`, `HSK_TESTNET_POOL`을 설정해야 한다.
- **기관 I4·I5** · 합성 `X/USD` 비교는 별도 `proposal` 미리보기 세션으로 제공한다. 10,000단위 매도에서 `B+C` 998,600 USD와 `D` 996,000 USD, 차액 2,600 USD를 재현했다. 기관 체인 133의 기존 배포·정산 영수증과 `Settled` 이벤트를 조회했고, 배포·정산 두 블록의 코드 해시와 현재 컴파일한 런타임을 대조했다. [기존 테스트넷 증거](../../../reports/dual-market/institution-testnet-evidence.json)
- **주문 대화창** · 개인과 기관 주문 입력이 `OrderChat`을 공유한다. 규칙으로 해석한 조건을 비교하고, 충돌은 필드별로 선택하며, 완화·모호·미지원 상태를 표시한다. 확인 후 기존 주문 입력칸에 반영하며 서명은 기존 버튼에서 수행한다. 기관 Account의 대화창은 인증된 자기 주문을 조회하고, 기관 공용 주문장은 주문 조회 토큰으로 상태를 확인한다. 이유 설명은 기록된 상태·견적을 사용하며 새로운 수치나 실행 권한을 만들지 않는다.
- **모델과 사용자가 결정한 기본값** · 개인 검토, 기관 검토·목표 및 화면 대화창의 외부 제공자는 OpenAI다. 명확한 초안과 상태 설명은 규칙으로 처리하고, 모델이 필요한 초안은 한 요청·120 출력 토큰 상한·엄격 JSON·짧은 캐시를 사용한다. 개인 주문 기본 최대 비용은 0.02 USDT, 최대 서비스 수수료는 0 USDT다. 체결 시나리오 테스트는 사용자가 수수료 한도 0.05 USDT를 설정하고 서명한다.

## 검증 결과

| 항목 | 결과 |
|---|---|
| 개인 수수료·복구·시장 등록의 변경 전 확인 | R5·R7 테스트 3개 실패, R6 가져오기 오류 1건 재현. 변경 후 개인·최적화 대상 43개 통과 |
| 기관 경로 비교의 변경 전 확인 | 비교·격리 테스트 2개 실패 재현. 변경 후 두 테스트 통과 |
| 대화창의 변경 전 확인 | 미완성 기준에서 대화창 테스트 5개 실패 재현. 현재 대화창 단위 테스트 8개 통과 |
| `scripts/integration/role_tests.py` | 임시 복사본에서 pytest 213개, Solidity 40개 통과 |
| `forge test --offline --root contracts` | 40개 통과. 공개 포크 전용 케이스 1개는 이 실행에서 건너뛰었고 포크 검증을 별도로 실행 |
| `npm run build` 및 `npm test` | 빌드 통과. Playwright 29개 통과 |
| 인수 시나리오 | 개인 직접 600 + DEX 400, 매칭 종료와 대기 구분, 응답 유실 뒤 동일 서명 재전송과 주문 중복 방지, 기관 부분 체결·잔량 취소 통과 |
| `make test-institution-ui` · `make institution-local` | 기관 두 브라우저 세션의 대기·부분 체결·잔량 취소 확인. 로컬 EVM 정산 `Confirmed`, `balancesReconciled: true` |
| `make test-fork` | QuoterV2 응답 3건, 독립 Settlement 빌드와 잔액 대조 7개, 포크 전용 테스트 2개 통과 |
| `make test-authorized-fork` | 로컬 Anvil IPC에서 600 WHSK 직접 + 400 WHSK DEX 혼합 체결, 영수증 상태 1 |
| `scripts/integration/interfaces.py` | API 프로젝션 11개와 서명·계약 벡터 확인 |

검토에서 재시작 중복 전송, DEX와 정산 승인 비용 혼용, 기관 주문 조회 소유권, 모호하거나 반대 방향의 한도를 적용하는 경로를 점검했다. 기관 대화 조회는 타 계정 404 및 미인증 401을 반환하고 계획이나 체결 기록을 만들지 않는 것을 테스트에서 확인했다. macOS의 Unix 소켓 경로 길이 문제를 피하도록 역할별 테스트 복사본과 pytest 임시 폴더를 `/tmp`의 짧은 경로에 둔다.

## 남은 검증

- **OpenAI 라이브 검증** · 현재 작업 실행에 쓸 API 키를 확보하지 못했다. 이전 실호출 결과는 HTTP 429 `credit_balance_exhausted`였다. 잔액이 있는 조직의 `OPENAI_API_KEY`, `LLM_PROVIDER=openai`, `LLM_MODEL`을 실행 프로세스에 주입한 뒤 개인·기관 주문 검토, 기관 목표 검토, 대화창의 모델 경로를 각각 확인하고 토큰 수를 남겨야 한다. 개인 검토는 `scripts.demo.llm_check`, 개인·기관 주문 검토는 `scripts.demo.hackathon.ai`의 합성 주문으로 재현할 수 있다. 대화창의 명확한 조건은 규칙이 먼저 처리하므로, 모델 경로는 `주문 수량을 23으로 둬 주세요`처럼 규칙에 바로 일치하지 않는 요청을 사용한다.
- 개인 체인 133은 배포 검증 명령과 불일치 테스트까지 완료했다. 실제 개인 테스트넷 시연에는 승인된 시장·배포 주소가 필요하다. 기관 브라우저의 v3 위임 서명 통합은 기존 CLI·API·도우미 이후 별도 작업이다.

이번 검증에서 테스트넷·메인넷 트랜잭션 전송은 0건이었다. 이 브랜치의 배포와 main 병합은 별도 승인 대상이다.
