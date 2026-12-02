# 메인넷 준비 상태

| 구성 | 판정 | 확인한 범위 |
|---|---|---|
| 개인 정산 릴리스 | FORK_VERIFIED | 서명 주문, 견적 재검증, 직접 및 잔량 스왑, 실제 잔액과 영수증 대조 |
| 개인 배포 도구 | FORK_VERIFIED | 최신 HSK 상태에서 Foundry 스크립트, 예산, 결과 manifest, 코드·역할 검증 |
| 메인넷 읽기 전용 웹 | LOCAL_READY | Docker의 Nginx와 API. 운영 도메인과 TLS 인증서는 미검증 |
| 기관 전용 주문장 | LOCAL_READY | 암호화 저장, 복수 기관 모의 원장, 지갑 서명, 목표 계산 |
| 기관 자산 인도 | LOCAL_READY | 로컬 EVM 매수·매도. 승인된 EVM 패킷 시뮬레이터 제공 |
| 실제 기관 플랫폼 | BLOCKED | 계정·API와 승인된 실자산 인도 프로필 필요 |
| 실제 모델 | LOCAL_VERIFIED | 로컬 Qwen3 API 및 도구 호출 검증. 운영 모델 설정과 비용은 미검증 |
| 공개 메인넷 배포 | 미실행 | 운영 주체의 지갑·역할·예산 및 별도 승인 필요 |

정산 코드와 스크립트의 Fork 결과, 실제 공개 배포 승인, 웹 운영 및 모델 운영의 상태가 서로 다르다. 현재 전체 프로젝트 판정은 PARTIAL이다. [배포 수치](../../reports/deployment_validation.json) · [최종 결과](../../reports/FINAL_BUILD_REPORT.md)
