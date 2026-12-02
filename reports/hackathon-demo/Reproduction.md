# HSK Dual-Market 촬영 및 재현

최종 영상은 85초, 1920×1080, H.264, 30fps입니다. 영어 자막을 화면에 포함했고, 동일한 내용을 English.srt로 제공합니다. 영상은 자막만으로 볼 수 있도록 무음으로 편집했습니다.

## 준비

- 저장소 루트에서 실행합니다. Node.js, Python 가상환경, Foundry의 Forge와 Anvil, Chrome 또는 Playwright Chromium, FFmpeg의 `libx264`와 FFprobe가 필요합니다. 작업공간을 처음 구성한다면 `make setup`을 실행합니다.
- 개인 녹화에는 HashKey Chain 공개 RPC로부터 포크 기준 블록을 읽을 수 있는 네트워크가 필요합니다. 컨트랙트 배포와 실행 트랜잭션은 IPC로 연결한 로컬 Anvil에서만 수행하며, 스크립트는 체인 ID 31337과 메인넷 전송 비활성 상태를 확인합니다.
- 기관 녹화는 루프백 서버와 매번 새로 생성되는 합성 계정, 키, SQLite 원장을 사용합니다. 개인과 기관 녹화는 기존 브라우저 지갑과 사용 중인 주문 DB를 사용하지 않습니다.

```sh
umask 077
capture=/private/tmp/hsk-hackathon
mkdir -p "$capture/intro" "$capture/retail" "$capture/institution" "$capture/ai"
```

컨트랙트 아티팩트를 준비합니다. Forge가 PATH에 없다면 설치 위치의 실행 파일을 사용합니다.

```sh
forge build --offline --root contracts --quiet
```

## 실제 화면과 로그 재수집

1. 로컬 웹 앱을 5189에서 열어 둡니다. 기존 통합 서비스가 실행 중이면 같은 세션을 사용합니다. 별도의 로컬 시작이 필요하면 새 터미널에서 `make dev-fork`를 실행합니다.
2. 아래 순서로 앱 화면과 실제 요청 결과를 수집합니다. 개인 촬영의 5291 포트와 8871 포트가 이미 사용 중이라면 `--ui-port`와 `--api-port`를 지정할 수 있습니다.

```sh
node scripts/demo/hackathon/intro.cjs "$capture/intro"
.runtime/venv/bin/python -m scripts.demo.hackathon.retail --out "$capture/retail"
node scripts/demo/hackathon/institution.cjs "$capture/institution"
```

첫 스크립트는 기존 앱에서 Retail과 Institutional 탭만 전환합니다. 개인 스크립트는 매수 제한 주문을 등록한 뒤 매도 주문을 입력하고 실제 서명, 화면 갱신, 실행 영수증을 기록합니다. 기관 스크립트는 사전 승인된 합성 상대의 서명 주문을 암호화해 전송하고 실제 Account 화면에서 주문 상태를 기록합니다. Case 6은 Case 5와 동일한 주문이 화면에 남아 있는 동안 새 주문이 들어오는 장면을 한 번에 녹화합니다.

## 로컬 LLM 검증

촬영에는 llama.cpp b12760의 OpenAI 호환 루프백 서버에서 Qwen3-1.7B Q8 모델을 실행했습니다. 아래에서 `llama-server`와 GGUF 파일을 내려받아 실행 경로를 정합니다. [llama.cpp b12760 릴리스](https://github.com/ggml-org/llama.cpp/releases/tag/b12760) · [Qwen3-1.7B GGUF](https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/tree/90862c4)

macOS ARM64 바이너리 압축 파일의 SHA-256은 `396fb1c5baef44c8b6b70d43c11df7cee4935010748df7803da5b924761c9c60`입니다. `Qwen3-1.7B-Q8_0.gguf`의 SHA-256은 `061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a`입니다. 모델과 실행기는 별도의 터미널에서 아래처럼 시작합니다.

```sh
llama-server -m /path/to/Qwen3-1.7B-Q8_0.gguf \
  --alias qwen3-1.7b-q8 --host 127.0.0.1 --port 11434 \
  --jinja --reasoning off --chat-template-kwargs '{"enable_thinking":false}' \
  --no-webui --no-webui-mcp-proxy --parallel 1 -c 4096 -n 192 --temp 0 --seed 42
```

```sh
LLM_PROVIDER=llamacpp LLM_MODEL=qwen3-1.7b-q8 \
  .runtime/venv/bin/python -m scripts.demo.hackathon.ai \
  --output "$capture/ai/live-local-review.json"
```

`provider`에는 실제 모델 API 응답과 모델이 요청한 도구만 기록됩니다. `scriptedProtocol`은 통합 경로를 독립 점검하는 자동 테스트입니다. 같은 파일에 실려 있으며, 영상과 실제 호출 집계에서는 제외합니다. 기관의 촬영 원본 주문은 모델 검증 요청에 포함하지 않습니다.

## 편집, 출력, 검수

```sh
node scripts/demo/hackathon/build-timeline.cjs "$capture" reports/hackathon-demo
node scripts/demo/hackathon/render-video.cjs "$capture/timeline.json" reports/hackathon-demo
ffprobe -v error -show_entries format=duration:stream=codec_name,width,height,r_frame_rate \
  reports/hackathon-demo/HSK-Dual-Market-Demo.mp4
```

편집기는 Playwright로 실제 웹 화면을 녹화한 클립과 스틸을 사용합니다. 입력·견적·영수증 시점은 녹화 중 저장한 마커로 찾습니다. 우측 증거 패널은 실행 JSON과 민감 필드를 제외한 추적 로그로 구성합니다. 1분 25초가 아닌 타임라인은 출력 전에 검증에서 실패합니다. 재촬영하면 새 지갑과 주문 ID를 만들어 포크 트랜잭션 해시와 주문 지문이 달라집니다. 현재 제출 영상의 자세한 값은 Verification.md에 있습니다.
