# Components

Back to the [README](../../README.md).

The web app reads evidence files and links to the explorer. The operator scripts send the settlement transactions. The browser does not send them.

| Component | Path | Role |
|---|---|---|
| Web app | `frontend/src` | Order screens, chat panel, receipt views. React 19, viem, Vite. |
| Backend | `backend/app` | Order book, matching and route comparison (`optimizer/search.py`), plan builder and preflight (`execution/settlement.py`, `execution/authorized.py`), Copilot (`agent/`), streaming chat at `/agent/chat/stream`. |
| Contracts | `contracts/src` | `QuotedRetailSettlement` (extends `Settlement`), `InstitutionalSettlement`. Solidity 0.8.26, Foundry. |
| Operator scripts | `scripts/demo` | `retail_testnet.py`, `institution.py` |
| Local model | Ollama | `qwen3:1.7b` and `qwen2.5:3b` on the user's machine |
