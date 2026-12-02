# 네트워크와 실행 권한

| 환경 | 체인과 데이터 | 실행 진입점 |
|---|---|---|
| MOCK | 합성 견적과 원장. 개인 정책 서명 도메인 31337 | 기본 `make dev` |
| LOCAL | 격리된 Anvil 31337 및 테스트 토큰 | `make institution-local` |
| MAINNET_FORK | 상위 HSK 177, 브라우저 서명은 로컬 31337. 승인 CLI 검증 전용 IPC는 로컬 노드의 도메인을 177로 설정 | `make dev-fork`, `make test-authorized-fork` |
| TESTNET | HSK 133, 승인된 기관 테스트 토큰·계약 | 기존 기관 testnet 전용 어댑터. 개인 풀과 유동성 미확인 |
| MAINNET | HSK 177, WHSK/USDT 0.30% 풀 | 읽기 전용 웹 또는 별도 승인 CLI |

개인 서버의 HSK_NETWORK와 HSK_ACTION_MODE가 네트워크와 동작을 결정한다. READ_ONLY와 PREVIEW는 제출 권한이 없고 SIMULATION은 Mock 또는 구성된 로컬 Fork 어댑터를 사용한다. APPROVED_EXECUTION은 독립 CLI에서 거래 문서, 체인, 팀 지갑, 계약 코드 해시와 예산을 검증한 경우에만 가능하다. LOCAL과 TESTNET에서 개인 거래를 제공하려면 해당 체인의 검증된 시장 공급자가 필요하다.

HSK_MAINNET_RPC와 HSK_FORK_RPC는 서버에서 설정한다. VITE_HSK_RPC는 브라우저에 공개되는 읽기 전용 주소다. 메인넷 풀·토큰·Factory·Router·Quoter 주소의 근거는 config/network/mainnet.json, 체인별 ABI와 계약 지원 범위는 shared/networks/settlement.json에 있다. 팀 정산 계약은 실제 배포 후 manifest로 지정한다.

메인넷 RPC는 https://mainnet.hsk.xyz, Explorer는 https://hsk.blockscout.com 이다. 테스트넷 RPC는 https://testnet.hsk.xyz, Explorer는 https://testnet-explorer.hskchain.net 이다. [공식 네트워크 정보](https://docs.hskchain.net/docs/Build-on-HashKey-Chain/network-info) · [공식 토큰 계약](https://docs.hskchain.net/docs/Build-on-HashKey-Chain/Token-Contracts)
