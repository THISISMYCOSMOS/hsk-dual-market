# 배포와 검증

## 웹 서비스

프로젝트 루트에서 `make setup`으로 의존성과 프런트 정적 파일을 준비한다. 데모는 `make dev`, 메인넷 읽기 전용 웹은 `docker compose -f compose.readonly.yml up --build -d`로 실행한다. 기본 HTTP 진입점은 http://127.0.0.1:5173 이다. `/engine/health`의 network와 action을 확인한다. 기관 서비스까지 같은 주소에서 제공하려면 기관 설정과 키 파일을 준비하고 `docker compose -f compose.readonly.yml -f compose.institution.yml -f compose.gateway.yml up --build -d`를 실행한다. 웹의 Institutional 탭이 게이트웨이의 /institution-api/ 경로를 사용한다. 공개 서비스는 기관이 관리하는 HTTPS 역방향 프록시 뒤에 배치한다. [기관 배포 절차](INSTITUTIONAL_DEPLOYMENT.md)

## 개인 정산 계약

1. Foundry와 solc 0.8.26을 준비하고 `make test`, `make test-fork`, `make deploy-check`를 실행한다. deploy-check는 임시 Fork에서 릴리스 스크립트와 영수증·바이트코드·역할을 검증한다.
2. 배포 환경에 HSK_MAINNET_RPC, DEPLOYER, PAUSE_ADMIN, SETTLEMENT_OPERATOR, FEE_RECIPIENT, DEPLOY_BUDGET_WEI, GAS_PRICE_CAP_WEI를 설정한다. 역할 주소, 지갑 잔액과 수수료 수령권을 담당자가 확인한다. 배포용 keystore는 별도로 보관한다.
3. contracts 디렉터리에서 아래 명령으로 해당 지갑과 현재 RPC 상태를 대상으로 시뮬레이션한다. 스크립트가 체인 ID와 L1·실행 가스 예산을 확인한다.

```sh
forge script script/DeployQuoted.s.sol:DeployQuoted --rpc-url "$HSK_MAINNET_RPC" --sender "$DEPLOYER" --gas-price "$GAS_PRICE_CAP_WEI"
```

4. 실제 배포 승인 후 동일한 명령에 Foundry keystore 옵션 `--account <별칭>`과 `--broadcast`를 추가한다. Foundry의 broadcast 기록과 생성 영수증을 보관한다. 이번 빌드의 manifest와 주소는 임시 Fork 전용이다.
5. 저장소 루트에서 다음 명령을 실행한다. 생성 트랜잭션·발신자·블록 해시·런타임 코드·immutable 구성을 검증한 후 새 파일을 쓴다.

```sh
.runtime/venv/bin/python -m contracts.script.record_deployment "$DEPLOYMENT_TX_HASH" .runtime/deployments/177/quoted-retail.json
.runtime/venv/bin/python contracts/script/verify_deployment.py "$HSK_MAINNET_RPC" .runtime/deployments/177/quoted-retail.json
```

6. manifest의 settlement와 runtimeHash를 승인 CLI의 HSK_TEAM_SETTLEMENT와 HSK_TEAM_CODE_HASH에 공급한다. 브라우저는 읽기 전용 상태에서 `/engine/health` 및 소량 견적을 확인한다. 팀 지갑, 참여자 정책·계약 서명, 별도로 승인된 가스 예산으로 CLI 시뮬레이션을 먼저 수행한다. Explorer는 소스 검증을 지원한다. 실제 공개 배포 후 동일 컴파일러·컴파일 옵션·생성자 인자로 소스 게시와 주소 확인을 수행한다. [공식 Explorer 안내](https://docs.hskchain.net/docs/Build-on-HashKey-Chain/Tools/Explorer)

기관의 외부 정산은 승인 자산·계정·EVM 프로필이 전제다. 완성된 참여자 서명 패킷은 `python -m backend.app.institutional.onchain packet.json`으로 읽기 전용 시뮬레이션한다. HSK_INSTITUTION_EVM_PROFILE 파일에는 rpc, chainId, contract, runtimeHash, asset, cash를 설정한다. 독립 모의 원장을 실제 기관 계좌에 연결하려면 해당 플랫폼 API와 자산별 승인 절차가 필요하다.
