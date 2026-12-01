# 기관 전용 서비스 실행

HSK_INSTITUTION_KEY_FILE은 32바이트 난수의 64자리 hex를 담은 파일 경로다. HSK_INSTITUTION_CONFIG는 별도 권한 설정 JSON 파일 경로다. 두 파일은 저장소 외부에 보관하고 전용 서비스 계정만 읽게 한다. 설정의 principals 키는 충분히 긴 무작위 접근 토큰의 SHA-256 hex이다. owner는 등록된 EVM 체크섬 주소다. balances는 모의 최초 보유량으로 재시작 때 기존 원장을 덮어쓰지 않는다.

```json
{"scope":"institution-demo-v1","principals":{"<token-sha256>":{"owner":"<wallet>","role":"trader"}},"balances":{"<wallet>":{"WHSK":100,"USDT":1000000}},"legCost":1,"operatorCost":2,"minimumProfit":0}
```

로컬 실행에는 HSK_INSTITUTION_DB를 전용 DB 경로로 설정한 후 아래 명령을 사용한다. 8770은 기관 API의 내부 포트다. 시연 화면은 `make demo-all`로 열리는 공통 주소에서 Institutional을 선택한다.

```sh
.runtime/venv/bin/uvicorn backend.app.institutional.service:create_app --factory --host 127.0.0.1 --port 8770 --no-access-log
```

컨테이너 실행 명령은 `docker compose -f compose.readonly.yml -f compose.institution.yml -f compose.gateway.yml up --build -d`이다. 공통 웹 게이트웨이의 /institution-api/ 경로로 접근하며 기관 DB는 전용 볼륨과 네트워크를 사용한다. Linux에서는 컨테이너의 UID 10001이 설정 파일과 키를 읽을 수 있도록 소유권을 준비한다. 접근 토큰과 지갑 개인키는 구분한다.

TLS를 서비스에서 직접 종료할 때는 uvicorn 명령에 `--ssl-certfile "$TLS_CERT_FILE" --ssl-keyfile "$TLS_KEY_FILE"`을 추가한다. 인증서의 호스트 이름이 접속 주소와 일치해야 한다. 컨테이너 앞에서 TLS를 종료하면 인증·주문 요청 본문과 Authorization 헤더가 프록시 로그에 남지 않도록 운영 설정을 확인한다.

승인된 기관 모델은 전용 프로세스에도 개인 서비스와 동일한 LLM_PROVIDER와 LLM_MODEL을 공급한다. 모델 키는 운영 secret 주입 경로로 전달한다. 기관 콘솔에서 주문 검토 및 자금 확보 목표 검토를 호출할 수 있다. 자금 목표와 보유량은 서버 내부에서 계산하며 모델에는 상태 코드만 반환한다.
