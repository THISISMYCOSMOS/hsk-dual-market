# 통합 검증

| 검증 | 관측 결과 |
|---|---|
| 백엔드 | 95개 통과. 수수료 구간, 서명, 원장 격리, 비용·자산 제약, 계획 재사용 차단 포함 |
| 프런트엔드 | TypeScript 및 Vite production build 통과. 기존 대형 번들 경고가 남아 있다. |
| 브라우저 | 19개 통과. 전용 기관 콘솔에서 두 지갑의 등록·미리보기·정산·자기 결과 조회 포함 |
| Solidity | 오프라인 단위·불변식 26개와 HSK Fork 테스트 2개 통과 |
| 개인 Fork | 3개 Quoter 응답, 7가지 별도 정산 대조, 서명된 혼합 체결 및 소유자별 잔액 검증 |
| 기관 실행 | 독립 원장의 자금 목표 2개, Local EVM 매수·매도 브라우저 검증, 승인 자산 패킷 시뮬레이션 |
| Docker | 별도 기관 컨테이너의 인증된 세션과 Nginx를 통한 개인 메인넷 읽기 전용 API 응답 |
| 인터페이스 | 11개 스키마 투영과 viem 계약 벡터 2개 |
| AI | 실제 stdio MCP 통과. 실제 LLM smoke는 MODEL_NOT_CONFIGURED, 모델 호출 0회 |
| 배포 | 최신 상태 Fork의 Foundry 배포 시뮬레이션, 로컬 생성 영수증·코드·역할·일시정지 검증 |

테스트 묶음 수치는 각 명령의 결과다. 같은 동작을 여러 층에서 검증하므로 테스트 건수를 거래 건수로 합산하지 않는다. 계량 근거는 [개인](retail_validation.json), [기관](institutional_validation.json), [AI](ai_agent_validation.json), [배포](deployment_validation.json)에 있다.
