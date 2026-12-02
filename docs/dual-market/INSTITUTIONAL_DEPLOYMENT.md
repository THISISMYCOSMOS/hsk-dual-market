# 기관 전용 서비스 실행

HSK_INSTITUTION_KEY_FILE은 32바이트 난수의 64자리 hex를 담은 파일 경로다. HSK_INSTITUTION_CONFIG는 별도 권한 설정 JSON 파일 경로다. 두 파일은 저장소 외부에 보관하고 전용 서비스 계정만 읽게 한다. 설정의 principals 키는 충분히 긴 무작위 접근 토큰의 SHA-256 hex이다. owner는 등록된 EVM 체크섬 주소다. balances는 모의 최초 보유량으로 재시작 때 기존 원장을 덮어쓰지 않는다.

```json
{"scope":"institution-v1","principals":{"<token-sha256>":{"owner":"<wallet>","role":"trader"}},"balances":{"<wallet>":{"WHSK":100,"USDT":1000000}},"legCost":1,"operatorCost":2,"minimumProfit":0}
```

컨테이너 실행 명령은 `docker compose -f compose.readonly.yml -f compose.institution.yml up --build -d`이다. 웹의 **Institutional** 탭에서 공통 게이트웨이의 `/institution-api/` 경로를 사용한다. 기관 API의 포트와 원장은 전용 컨테이너 네트워크 및 볼륨에 배치한다. Linux에서는 컨테이너의 UID 10001이 설정 파일과 키를 읽을 수 있도록 소유권을 준비한다. 접근 토큰을 발급받은 기관은 등록된 지갑으로 주문에 서명한다.

운영 환경에서는 HTTPS 프록시를 웹 서비스 앞에 두고, 인증·주문 요청 본문과 Authorization 헤더가 프록시 로그에 남지 않도록 설정한다.

승인된 기관 모델은 전용 프로세스에 LLM_PROVIDER와 LLM_MODEL을 공급해 활성화한다. 모델 키는 운영 시크릿 주입 경로로 전달한다. **Institutional** 탭에서 주문과 자금 목표를 검토할 수 있다. 서버가 내부에서 계산한 결과의 상태 코드만 모델에 전달한다.
