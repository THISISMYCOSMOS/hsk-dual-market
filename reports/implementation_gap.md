# 후속 구현과 검증

이 문서는 PART 0 감사 시점의 격차를 기록한다. 이후 구현과 잔여 항목은 [최종 빌드 보고서](FINAL_BUILD_REPORT.md)에 있다.


P0는 해당 PART의 실행을 허용하기 전 충족할 조건, P1은 같은 PART의 최적화·운영 검증이다. 아래 신규 경로는 제안한 위치이며 아직 파일이 없다. 계약 v1/EIP-712 서명과 기존 DB는 변경 전후 호환성을 따로 시험한다.

| PART · 우선 | 작업과 관련 경로 | 선행 조건 | 완료 검증 |
|---|---|---|---|
| 1 · P0 | `backend/app/optimizer/search.py`, `economics/bounds.py`, 신규 `backend/app/optimizer/objective.py`. 참여자별 양수 하한, 수량·지정가·승인 비용·직접 대금 보존을 공통 평가 규격으로 추출한다. 최대 7개 주문·128조합 등 탐색 한계와 미탐색 범위를 명시한다. | 정수 단위, 비용 귀속 및 동률 우선순위 합의 | 소규모 주문장의 완전탐색 기준값과 매수·매도, 복수 상대, 부분·혼합 후보를 대조. 합계가 양수여도 한 사용자가 손해이면 미체결 |
| 1 · P0 | `backend/app/economics/fees.py`, `operator.py`, `quote_engine/provider.py`, `execution/authorized.py`. 1쌍 비용회수 정책을 다자·혼합까지 확장하고 운영자 수익과 사용자 순절감액의 목표·우선순위를 확정한다. | 동일 블록의 DEX 기준, L1·L2·승인비, HSK→USDT 환산, 서명 가능한 사용자별 상한 | 측정 비용/미확인 비용/재사용 승인/부분 체결/반올림 경계별로 실제 영수증과 비교. 수수료 0인 결과와 운영 손실도 기록 |
| 1 · P0 | `backend/app/execution/{settlement,fork,authorized}.py`, `contracts/src/{Settlement,QuotedRetailSettlement}.sol`. 실행 직전 비용과 새 견적으로 계획을 검증하고 동일 승인 범위 안에서 재탐색한다. | 주문 서명과 정산 서명의 대응, 멱등 저널, 체인·배포 식별 | 견적·가스·승인 변경, 만료, 중복 제출, 노드 재시작 시 무자금 이동 또는 단 한 건의 일치 영수증 확인 |
| 1 · P1 | `frontend/src/DualMarket.tsx`, `frontend/src/LocalOrder.tsx`, `frontend/src/engine.ts`. 정책 서명에 비용 항목과 최소 순절감액을 표시하고 비교 기준·실제 영수증을 연결한다. | 1단계 API·서명 필드 확정 | 브라우저에서 금액→서명→저장→부분/혼합 체결과 잔량, 사용자별 예상·실측 결과 대조 |
| 2 · P0 | `backend/app/institutional/{private,api,preorders}.py`, `frontend/src/privateOrder.ts`, 신규 `backend/app/institutional/access.py`. AES-256-GCM 키·nonce·버전·이전 암호문 이행, 기관별 주체 인증과 RBAC, 별도 저장소/서비스 경계를 정한다. | 기관 식별, 역할 및 키 보관·복구 책임 | 테넌트 교차 조회·변경 거절, 만료·서명·무결성 검사, 서비스 재시작 뒤 허가된 주문만 복구. 원문 로그 검사 |
| 2 · P0 | `backend/app/institutional/{demo,routing,markets}.py`, `models/tables.py`, 신규 `backend/app/institutional/book.py`. 지속되는 복수 기관 등록 주문과 금융·결제 제약을 공통 목적함수로 연결한다. | 실제 호가/합성 입력 구분, 권한, PART 1 평가 규격 | 서로 다른 세션의 등록 주문, 만료·동시 체결·잔량·비용, 단일/복수 상대 최적해와 무후보를 검증 |
| 2 · P1 | `backend/app/institutional/{relay,settlement}.py`, `contracts/src/InstitutionalSettlement.sol`. 체결 확정과 정산 실패·재시도·대사를 연결하고 선택 상대별 전달 필드를 최소화한다. | 외부 기관 인터페이스·권한 또는 명시적 Mock 계약, 통화·결제 기한 | 정산 거절·중복 통지·재시작 시 중복 인도 방지. 수신 기관별 페이로드와 원장 차액 대조. TEE 원격 증명은 별도 향후 과제 |
| 3 · P0 | `backend/app/agent/{intent,tools,worker}.py`, 신규 `backend/app/agent/orchestrator.py`. 공유 LLM 모델, 실제 도구 호출 및 결과 재입력, 계획·재계획, 승인 경계를 연결한다. | PART 1·2 도구 스키마, 테스트 모델/API 접근, 서버측 인증·비용 한도 | 양 시장에서 실제 모델 호출 ID와 도구 인자/결과를 대조. 만료·가용량 변경 시 재계획, 승인 초과 시 정지, 모델 중단 시 명확한 실패 |
| 3 · P0 | 신규 `backend/app/agent/private_context.py`, `backend/app/institutional/api.py`, `frontend/src/AgentQuery.tsx`. 기관 원문을 제거한 허용 필드만 모델 요청과 도구 결과에 전달한다. | PART 2 기관 식별·세션 권한 | 실제 전송 경계에서 캡처한 요청·로그에 원문·복호화 키·다른 기관의 식별정보가 없는지 검증 |
| 3 · P1 | `docs/dual-market/FINAL_REQUIREMENTS.md`, `backend/app/agent/tools.py`. 해당 대회와 시즌의 공식 기술 가산점 요건을 확인하고 실사용 기능과 연결한다. | 공식 대회명·규정 원문, 해당 기술 접근권 | 규정 버전·URL, 실제 기능 진입점과 호출 증빙을 짝지어 제출 |
