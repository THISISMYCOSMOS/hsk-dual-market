# 파일 정리 기록

| 경로 | 처리와 이유 |
|---|---|
| contracts/script/check_vectors.ts | PART 0에서 중복 검증 스크립트를 제거했다. 현재 벡터 검사는 scripts/integration/check-vectors.cjs에서 실행한다. |
| scripts/demo/compare_institution.py | 폐기된 기관 RFQ 정책 비교 스크립트를 제거했다. 기관 기준 정책과 결과는 현재 검증 보고서에 기록한다. |
| scripts/integration/contract_test.py | 보관된 ZIP에서 옛 계약을 꺼내 실행하던 테스트 래퍼를 제거했다. 표준 테스트 진입점은 make test 및 test-fork이다. |
| shared/abi/Settlement-v1.build.json | 이전 빌드 ABI는 archive/pre-part0/shared/abi/Settlement-v1.build.json에 보존했다. |

PART 1~4에서는 파일 안의 이전 수수료 계산과 단일 단계 로컬 모델 선택기를 교체했다. 메인넷 원시 자료, 과거 Fork 결과, 가스 측정과 백테스트 자료는 보존했다. [PART 0 정리 근거](cleanup_log.md)
