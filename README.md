# HSK Dual-Market

HashKey Chain에서 거래자가 서명한 조건을 지키면서 비용을 줄일 수 있는 경로를 찾는 프로그램이다. 개인은 WHSK/USDT 거래를, 기관은 승인된 상대방과의 비공개 주문을 다룬다.

| 파트 | 동작 | 검증 상태 |
|---|---|---|
| 개인 | HSKSwap 전량 견적과 직접·혼합 체결을 비교하고, 수수료 차감 후 양측 모두 이득인 후보를 선택한다. | 실제 HSK 상태를 복제한 로컬 Fork 정산과 지갑 잔액 대조 |
| 기관 | 독립 서버가 서명 주문을 암호화해 보관하고 승인 상대를 조합한다. 자금 확보 목표와 부족액도 계산한다. | 모의 기관 원장, 별도 Local EVM 토큰 인도 |
| AI | 공통 모델 도구 루프가 각 서비스에 허용된 계산기를 호출하고 계획을 검토한다. | 실제 MCP 연결 및 서명 승인 검증. 실제 모델 호출은 설정이 없어 BLOCKED |

## 실행

Python 3.12, Node 22, npm을 준비한다. Fork와 계약 검증에는 Foundry와 solc 0.8.26이 필요하다.

```sh
make setup
make dev
```

기본 웹 주소는 http://127.0.0.1:5173 이다. 기본 실행은 합성 데모다. `make dev-fork`는 `make demo-all`과 같은 통합 거래 화면, `make demo-private-goal`은 독립된 기관 주문장의 목표 달성·미달 시나리오를 실행한다. 기관 주문장은 같은 웹의 Institutional 탭에서 연다. [기관 서비스 실행](docs/dual-market/INSTITUTIONAL_DEPLOYMENT.md)

개인과 기관을 함께 시연할 때는 `make demo-all`을 실행한다. 개인과 기관 모두 http://127.0.0.1:5189/ 에서 연다. Retail과 Institutional 탭으로 전환한다. 기관 주문 3개가 자동 등록되며 Institutional → Private order desk → Import session file에서 터미널에 표시된 demo-session.json을 선택하면 매도 주문이 열린다. Ctrl+C로 두 서비스를 종료한다.

## 검증과 배포

- `make test`는 프런트 빌드, 브라우저, Solidity 및 백엔드 회귀 테스트를 실행한다.
- `make test-authorized-fork`는 승인형 개인 혼합 체결을 로컬 Fork에서 실행한다. `make deploy-check`는 최신 상태 Fork에서 배포 스크립트와 바이트코드를 검증한다.
- `make test-institution-ui`는 기관 매수·매도 화면과 로컬 EVM 잔액을 대조한다.
- `make test-deployment`는 임시 Docker 프로젝트에서 두 웹 서비스를 빌드·기동하고 로컬 HTTP 응답을 확인한다.
- `.runtime/venv/bin/python -m scripts.demo.llm_check`는 승인된 모델 설정이 있으면 합성 주문으로 실제 모델·도구 왕복 호출을 검증한다.
- `make backtest`는 보관된 과거 데이터를 재생한다. 당시 거래 조건·비용·수익 수치는 보관 자료에 해당한다.

[최종 빌드 보고서](reports/FINAL_BUILD_REPORT.md) · [구조](docs/dual-market/FINAL_ARCHITECTURE.md) · [시연](docs/dual-market/DEMO_GUIDE.md) · [배포 절차](docs/dual-market/DEPLOYMENT.md) · [준비 상태](docs/dual-market/MAINNET_READINESS.md) · [환경변수](.env.example)

[최초 저장소 감사](reports/repository_audit.md) · [파일별 분류](reports/file_inventory.csv) · [정리 내역](reports/deleted_files.md)
