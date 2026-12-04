# OptiMarket 데모 영상 재현

영상은 2분, 1920×1080, 30 fps, H.264 MP4다. 화면에 붙인 영어 자막과 같은 타이밍의 English.srt를 제공한다. 자막 중심의 무음 영상이다.

## 작업 환경

Node.js와 Chrome 또는 Playwright Chromium, 프로젝트 Python 가상환경, Foundry Forge·Anvil, FFmpeg와 FFprobe가 필요하다. 저장소를 처음 구성하는 경우 make setup을 실행한다. Ollama의 qwen3:1.7b 모델을 사용하는 루프백 서비스가 필요하다.

데모 브랜치의 첫 터미널에서 앱을 시작한다. 예시는 기존 작업의 포크와 겹치지 않는 포트를 사용한다. HSK_OLLAMA_URL에는 자신의 로컬 Ollama 주소를 지정한다.

~~~sh
export PATH="$HOME/.foundry/bin:$PATH"
LLM_PROVIDER=ollama HSK_OLLAMA_URL=http://127.0.0.1:11434 \
  HSK_FORK_UI_PORT=5199 HSK_FORK_API_PORT=8791 HSK_FORK_RPC_PORT=8763 \
  HSK_PRIVATE_PORT=8792 make dev-fork
~~~

## 녹화와 편집

두 번째 터미널에서 전체 과정을 실행한다.

~~~sh
scripts/demo/hackathon/record-optimarket.sh
~~~

기존 원본 캡처가 있으면 같은 입력으로 다시 편집할 수 있다.

~~~sh
OPTIMARKET_RENDER_ONLY=1 scripts/demo/hackathon/record-optimarket.sh \
  .runtime/optimarket-capture reports/optimarket-demo
~~~

- Copilot의 세 질문은 빈 입력창에서 시작해 문장 전체를 타이핑하고 Send를 클릭할 때까지 녹화한다. Qwen3가 읽기 전용 메인넷 조회 도구를 선택한다. 답변은 WHSK 한 개의 가격과 예상 수령액을 먼저 보여주고, 최근 거래와 수수료를 짧게 설명한다. 주문 초안은 사용자가 확인한 뒤 양식에 반영된다.
- 개인 체결 세 건은 녹화기가 실행하는 새 Anvil 포크에 테스트 지갑과 서명된 주문을 만든다. 영수증을 해당 노드에서 다시 조회한다.
- 기관 주문 세 건은 같은 브라우저 탭의 HSK/USD 기관 화면에서 작성한다. Buy 또는 Sell을 고르고 수량과 지정가를 입력한 뒤 매번 Place order를 누른다. 즉시 체결, 계속 대기, 대기 후 체결을 실제 주문 목록에서 확인한다.
- 영상의 질문, 답변과 자막을 영어로 표시한다. 개인 장면에서는 녹화할 때 주문 상태의 한국어 안내 문장만 같은 의미의 쉬운 영어 문장으로 표시한다.
- 원본 클립과 마커는 .runtime/optimarket-capture에 남는다. 영상의 장면과 각 구간은 Timeline.md에 정리했다.
- 모든 장면에서 앱 뷰포트 전체를 원본 화면비로 보여준다. 주문 양식, 실행 결과, 채팅 패널의 위치를 화면 안에서 확인할 수 있다.
- 녹화기는 실제 브라우저 포인터 이벤트 위치에 커서를 표시한다. Buy와 Sell 선택, 가격 필드 포커스, 자릿수별 타이핑, 입력 후 확인을 1배속 장면으로 사용한다. 초안에서 수량과 가격을 고르고 확인하는 장면도 1배속이다.
- 메인넷 응답과 거래 확인 대기 시간은 편집했다. 선택한 조건과 입력한 가격을 확인할 시간을 주고, 체결 결과를 읽을 수 있도록 결과 화면을 길게 유지한다. 새로 녹화하면 블록, 주문 지문, 거래 해시, 시세가 달라진다.

## 검수

~~~sh
ffprobe -v error -count_frames \
  -show_entries format=duration:stream=codec_name,width,height,r_frame_rate,nb_read_frames \
  reports/optimarket-demo/OptiMarket-Demo.mp4
ffmpeg -v error -i reports/optimarket-demo/OptiMarket-Demo.mp4 -f null -
~~~

검수 기준은 120초와 3,600프레임이다.

시나리오별 결과와 코드 위치는 Verification.md, 실행 수치와 스트리밍 이벤트는 Scenario-Evidence.json 및 Retail-Engine-Trace.jsonl에서 확인한다.
