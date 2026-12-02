# Run the local LLM (Ollama)

Back to the [README](../../README.md).

The Copilot and the draft assistant use models that run on your machine through Ollama. The app refuses a model URL that is not on loopback and a model name containing `cloud`.

1. Install Ollama from https://ollama.com/download.
2. Start the server on loopback with one loaded model:

   ```sh
   OLLAMA_NO_CLOUD=1 OLLAMA_MAX_LOADED_MODELS=1 ollama serve
   ```

3. In a second terminal, pull both models:

   ```sh
   ollama pull qwen3:1.7b     # Copilot tool choice and trade review
   ollama pull qwen2.5:3b     # order drafts and pool-question topics
   ```

4. Start the app with the provider set (from the repository root):

   ```sh
   LLM_PROVIDER=ollama make dev-fork
   ```

Environment variables the code reads:

| Variable | Default | Effect |
|---|---|---|
| `LLM_PROVIDER` | empty | `ollama` turns the model on. If it is empty but a model variable is set, the provider is `ollama`. |
| `HSK_OLLAMA_URL`, `LLM_BASE_URL` | `http://127.0.0.1:11434` | Ollama address. Must be `http` on `localhost`, `127.0.0.1` or `::1` with an explicit port. Anything else disables the model. |
| `HSK_TRADE_MODEL` | `qwen3:1.7b` | Model for Copilot tool choice and trade review. Falls back to `LLM_MODEL`. |
| `HSK_CHAT_MODEL` | `qwen2.5:3b` | Model for drafts and pool-question topics. Falls back to `LLM_MODEL`. |
| `LLM_TIMEOUT` | 15 s | Per-request limit. Drafts are capped at 15 s. |
| `AGENT_MAX_RUNTIME`, `AGENT_MAX_TOOL_CALLS`, `AGENT_MAX_EXECUTION_STEPS` | 30 s (max 90), 5 (max 8), 4 (max 8) | Limits for the trade-review loop |
| `HSK_MAINNET_RPC`, `HSK_MAINNET_RPC_URL`, `MARKET_DATA_MODE` | `https://mainnet.hsk.xyz`, `MAINNET` | Where the Copilot's read-only market tools read |
| `RPC_TIMEOUT_SECONDS`, `MARKET_CACHE_TTL_SECONDS` | 3 s, 5 s | Read timeout and cache time for pool and quote reads |

Requests to Ollama use a 2,048-token context, thinking off, `keep_alive` of 5 minutes, one inference at a time per server process, and a 120-token cap for drafts.

**Check that it works.**

```sh
curl -s http://127.0.0.1:11434/api/tags                          # lists qwen3:1.7b and qwen2.5:3b
LLM_PROVIDER=ollama .runtime/venv/bin/python -m scripts.demo.llm_check
```

`llm_check` uses a synthetic order book and has no submission tool. It prints `status` `PASS`, `FAIL`, or `BLOCKED` with `MODEL_NOT_CONFIGURED`, and the tools the model chose. In the app, ask "What is the pool state?" in the chat panel. Each tool start event shows `selectedBy` as `model` or `server`.

**CPU and load.** No CPU-only benchmark is recorded in the repo. The documented validation run (2026-12-03) limited Ollama to one loaded model and one parallel request, and its log showed 4 CPU threads and Apple Metal. Timings from that run: 1.3 s to 4.9 s for server-routed read tools, 11 s to 12 s for drafts that call `qwen2.5:3b`. TODO: measure on a CPU-only machine before claiming it.

**If the model is unavailable.** The app keeps working. The server has a rule planner that chooses the read-only tools from the user's words. It runs the same tools when Ollama is down, times out or returns no valid tool call, and it prints the numbers from the tool results. The stream then reports `MODEL_TOOL_SELECTION_UNAVAILABLE` or `MODEL_SELECTED_NO_TOOLS`. Explicit drafts such as "sell 1,000 WHSK, minimum 0.08" are parsed by rules first. If the draft model returns nothing valid, the chat asks for the exact conditions again. Without `LLM_PROVIDER`, the trade-review endpoint returns `MODEL_NOT_CONFIGURED`.

Other checks from `docs/dual-market/AI_AGENT_SPEC.md` (not run for this README; they load the models): `LLM_PROVIDER=ollama .runtime/venv/bin/python -m scripts.demo.hackathon.ai` and `.runtime/venv/bin/python -m scripts.demo.local_ai_bench --model-only qwen3:1.7b qwen2.5:3b`.
