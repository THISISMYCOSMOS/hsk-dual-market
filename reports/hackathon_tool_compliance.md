# 서울 Track 1 기술 확인

주최 측은 Track 1의 예시로 HSKSwap을 명시하고 공식 권장 제품·프레임워크에 가산점을 부여할 수 있다고 안내한다. 데모 발표팀 및 상금 수령에는 메인넷 배포 조건이 있다. 이번 빌드는 HSKSwap Quoter와 Router를 실제 Fork에서 사용했다. 개별 MCP SDK의 가산점 인정 여부는 확인되지 않았다. [주최 측 안내](https://luma.com/mwn8lt3q)

도구 호출에는 공식 Python MCP SDK를 사용했다. 모델 함수 호출은 서버 측 실행 결과를 다음 모델 요청에 전달하는 API 흐름을 구현했다. [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) · [OpenAI 함수 호출 문서](https://developers.openai.com/api/docs/guides/function-calling)

HSP 문서는 지불 mandate, 외부 지갑 서명, Coordinator 제출 및 검증용 SDK/MCP를 설명한다. 기관의 주문 매칭 및 자산 인도와 적용 범위가 다르고, 이 프로젝트에 승인된 HSP Coordinator 자격증명과 실제 mandate가 없어 HSP 결제 연동은 미검증이다. [HSP 개발자 안내](https://hsp-hackathon.hashkeymerchant.com/docs)
