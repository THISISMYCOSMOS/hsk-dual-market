# 기관 전용 서비스 실행

HSK_INSTITUTION_KEY_FILE은 32바이트 난수의 64자리 hex를 담은 파일 경로다. HSK_INSTITUTION_CONFIG는 별도 권한 설정 JSON 파일 경로다. 두 파일은 저장소 외부에 보관하고 전용 서비스 계정만 읽게 한다. 설정의 principals 키는 충분히 긴 무작위 접근 토큰의 SHA-256 hex이다. owner는 등록된 EVM 체크섬 주소다. balances는 모의 최초 보유량으로 재시작 때 기존 원장을 덮어쓰지 않는다.

```json
{"scope":"institution-demo-v1","principals":{"<token-sha256>":{"owner":"<wallet>","role":"trader"}},"balances":{"<wallet>":{"WHSK":100,"USDT":1000000}},"legCost":1,"operatorCost":2,"minimumProfit":0}
```

로컬 실행에는 HSK_INSTITUTION_DB를 전용 DB 경로로 설정한 후 아래 명령을 사용한다. 콘솔은 http://127.0.0.1:8770/ 에서 연다.

```sh
.runtime/venv/bin/uvicorn backend.app.institutional.service:create_app --factory --host 127.0.0.1 --port 8770 --no-access-log
```

컨테이너 실행 명령은 `docker compose -f compose.institution.yml up --build -d`이다. 이 배포는 전용 볼륨과 네트워크를 생성한다. Linux에서는 컨테이너의 UID 10001이 설정 파일과 키를 읽을 수 있도록 소유권을 준비한다. 접근 토큰과 지갑 개인키는 구분한다.
