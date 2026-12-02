# HSK Dual-Market

Matches opposite orders on HashKey Chain, compares each match with the HSKSwap quote, and lets a local AI copilot draft orders that the user signs and a contract enforces.

![Hero: the Copilot fills the order form, then the Execution History tab shows a settled trade on chain 133 with the explorer link](docs/media/01-hero.gif)
<!-- GIF TODO: hero, one flow, <=10 s, <=800 px wide, <8 MB.
Start frame: Retail page, empty Market order form, chat panel open.
Steps: type "sell 1000 WHSK at 0.08" in the chat -> draft appears -> click apply -> cut to #Execution History -> "Retail testnet settlement receipt" -> click tx link -> explorer page.
End frame: explorer page for tx 0x2c78...f2e0 showing status Success and block 36520077. Mask wallet addresses and any .env or RPC secrets. Note the commit hash the GIF was recorded from. -->

[Demo video](TODO-video-url) | [Retail trade tx on chain 133](https://testnet-explorer.hskchain.net/tx/0x2c784ec8d1b18df4538adf70458a911f617dd51ea154d6456fed520c327cf2e0) | [Institutional settlement tx on chain 133](https://testnet-explorer.hskchain.net/tx/0xb67ca2699f27cdd75376c04f10427541e5b715f94a9b83074e25531121dca1ac) | [Pitch deck](TODO-deck-url)

Status: hackathon prototype. Settlement on HashKey testnet (chain 133) is executed by script and the web app shows the receipts. Read [Status and limitations](#status-and-limitations) before you judge the numbers.

## What it does

Two traders with opposite orders on the same pair can swap with each other instead of each paying a DEX. The service compares a direct match with the HSKSwap quote for the same order. It settles the direct match only when both sides end up better off after costs.

- **Retail.** Seller and buyer of WHSK are matched directly. Each side is compared with the DEX-only result for the same amount (the "benchmark").
- **Institutional.** An institution signs a mandate (side, quantity, limit price, expiry, allowed counterparties). The settlement contract checks the mandate on chain.
- **Copilot.** A local model (Ollama, `qwen3:1.7b`) answers pool questions with read-only market tools and drafts order fields. It has no tool to register, sign, send or fill an order.

Every on-chain claim in this README links to a transaction or address on chain 133. See [On-chain proof](#on-chain-proof-on-hashkey-testnet-133).

## Demo walkthrough

Each GIF shows one flow. The text below each GIF is enough without the image.

### 1. Ask the Copilot about the pool (Retail page)

The chat panel on the Retail page answers "what is the pool state" with tools that read HashKey mainnet (chain 177) read-only. The "HashKey Chain pool" block is collapsed by default and refreshes every 15 s while visible.

![The chat panel shows pool state, price impact and block number for the WHSK/USDT pool on chain 177](docs/media/02-copilot-pool.gif)
<!-- GIF TODO: step 1, <=8 s. Start: Retail page, chat empty. Action: ask "What is the pool state?" Show tool progress, then the answer with block number and "READ_ONLY"/mainnet label. End frame: finished answer with block number visible. -->

### 2. Draft an order, review it, apply it (Retail page)

The user writes "sell 1000 WHSK, minimum 0.08". The Copilot returns a draft. "Final order form conditions" lists the proposed fields. Nothing is registered until the user confirms the fields and then signs with a wallet.

![The order form holds SELL 1000 WHSK at 0.08 after the user confirmed the draft; no order is registered yet](docs/media/03-draft-apply.gif)
<!-- GIF TODO: step 2, <=8 s. Start: empty Market form. Action: send the draft request, open "Final order form conditions", confirm the fields. End frame: form filled, message "Changes applied to the order form. Review the order before signing." visible. -->

### 3. Read the retail receipt from chain 133 (Execution History tab)

Open `/#Execution%20History`. The "Retail testnet settlement receipt" panel shows the settlement tx, block, route (`DIRECT_MATCH`), both fills against their DEX benchmark, and the operator gas. The tx hash opens the explorer.

![The Retail testnet settlement receipt panel with the seller and buyer rows and the explorer link to the settlement tx](docs/media/04-retail-receipt.gif)
<!-- GIF TODO: step 3, <=8 s. Start: #Execution History tab scrolled to the retail receipt panel. Action: hover the Seller and Buyer rows, click the tx link. End frame: explorer tx page with Status Success, block 36520077. -->

### 4. Institutional order and receipt (Institutional page, Execution History tab)

On the Institutional page the user places a signed order and opens Account to see Orders and Funding. The on-chain settlement of the institutional demo is shown in "Testnet settlement receipt" on the Execution History tab.

![The Testnet settlement receipt panel for the institutional settlement with the Settled event and explorer link](docs/media/05-institution-receipt.gif)
<!-- GIF TODO: step 4, <=10 s. Start: Institutional page with a pair selected. Action: Account -> Orders -> Settlement review -> Fill receipt, then #Execution History -> Testnet settlement receipt. End frame: receipt panel with the settlement tx link. Record the order flow on the local engine and say so in the caption. -->

Recording note: record from the commit in the footer of this file, on a clean state, with the testnet settings below. Re-record when the UI changes.

## Screen structure

The app has two entry points. Names below are the labels in the UI.

### Home page (`/`): HSK Dual-Market

| Area | What is on it | Demo step |
|---|---|---|
| Header | Title "HSK Dual-Market". Market switch: **Retail** and **Institutional**. | 1-4 |
| Retail: order type | **Market** and **Limit** buttons. Limit is disabled in read-only mode. | 2 |
| Retail: "Order entry" card | Pair "WHSK / USDT", labeled "Market execution" or "Limit order". Side switch, quantity, "Execution settings" and "Local wallet setup" (collapsed). | 2 |
| Retail: "Trade result" card | "Execution Route" with the DEX, direct and hybrid candidates, then transaction hash, chain ID and token balances. | 2 |
| Retail: footer | Market status and execution status ("Confirmed" when done). | 2 |
| Chat panel (order assistant) | Collapsed "HashKey Chain pool" block, conversation, "Live order status", "Recent order updates", "Final order form conditions". Menu: New chat, Chat history, Expand chat, Collapse chat, Regenerate last reply. | 1, 2 |
| Institutional: toolbar | Pair picker and an **Account** button. | 4 |
| Institutional: "Institution account management" | Two tabs, **Orders** and **Funding**. Orders shows "Account orders", "Settlement review" and "Fill receipt". Funding shows "Funding target", "Funding projection" and "Agent review". | 4 |
| Institutional: status line | "Previous settlement" status of the last settlement. | 4 |

### Workspace pages (`/#<tab name>`): HSK Smart Execution

The header shows "Settlement: HashKey Testnet 133" when the app is built with `VITE_HSK_SETTLEMENT_CHAIN=133`. The side bar shows "HashKey Chain 177" on market pages and "Local engine 31337" on the others.

| Tab | Page title | Main panels | Demo step |
|---|---|---|---|
| Trade | Trading workspace | "Order terms" (READ_ONLY), "Pre-trade review", then market observations | not used |
| Orderbook | Order book | Registered orders table | not used |
| Agent Activity | Agent activity | Agent query box and the event list | not used |
| Execution History | Execution history | Executions, "Fork settlement receipt", "Retail testnet settlement receipt", "Testnet settlement receipt" | 3, 4 |
| Analytics & Verification | Market verification | "WHSK / USDT · 30-day volume", "Standing order scenarios" (BACKTEST), "Operating costs" (BACKTEST), simulation | not used |
| Order Entry | Order entry | Local order form (local engine only) | not used |

## Architecture

```mermaid
flowchart LR
    U[User wallet] -->|signs order| W[Web app<br/>React + viem]
    W -->|chat, orders| B[Python backend<br/>matching, route comparison,<br/>Copilot tools]
    B -->|local inference| M[Ollama<br/>qwen3:1.7b]
    B -->|read-only quotes| MN[(HashKey mainnet 177<br/>HSKSwap pool, Quoter)]
    O[Operator scripts<br/>retail_testnet.py<br/>institution.py] -->|settlement tx| C[Settlement contracts<br/>chain 133]
    B -. order and plan data .-> O
    C --> E[Explorer]
    W -->|receipts from JSON evidence| E
```

The web app reads evidence files and links to the explorer. The operator scripts send the settlement transactions. The browser does not send them.

| Component | Path | Role |
|---|---|---|
| Web app | `frontend/src` | Retail and institutional order screens, chat panel, receipt views. React 19, viem, Vite. |
| Backend | `backend/app` | Order book, matching, route comparison against the DEX quote, Copilot tools and streaming chat (`/agent/chat/stream`). |
| Contracts | `contracts/src` | `QuotedRetailSettlement` (retail), `InstitutionalSettlement` (institutional). Solidity 0.8.26, Foundry. |
| Operator scripts | `scripts/demo` | `retail_testnet.py` and `institution.py` settle on chain 133. |
| Local model | Ollama | `qwen3:1.7b`. Runs on the user's machine. |
| Chains | 177, 133, 31337 | 177: read-only quotes. 133: settlement. 31337: local fork or mock for browser flows. |

## On-chain proof on HashKey testnet 133

Explorer: https://testnet-explorer.hskchain.net. All rows come from the JSON files under `reports/dual-market/` and `shared/networks/settlement.json`.

### Transactions

| What | Tx | Block | Result |
|---|---|---|---|
| Retail settlement, `DIRECT_MATCH` | [0x2c784ec8...f2e0](https://testnet-explorer.hskchain.net/tx/0x2c784ec8d1b18df4538adf70458a911f617dd51ea154d6456fed520c327cf2e0) | 36520077 | status 1, gas used 733,933 |
| Setup: operator tops up buyer gas (0.002 HSK) | [0xd92dcd63...1324](https://testnet-explorer.hskchain.net/tx/0xd92dcd635eb384b117d209aa491295a6ec705d1cda50c2d1b217678d7a741324) | 36519623 | status 1 |
| Setup: seller wraps 0.012 HSK to WHSK | [0xee780550...f2d](https://testnet-explorer.hskchain.net/tx/0xee780550d3f86757196cbb7e0b0165650449bc957f63de04580dac31e0686f2d) | 36519626 | status 1 |
| Setup: seller approves 0.012 WHSK | [0x842d811d...9e30](https://testnet-explorer.hskchain.net/tx/0x842d811d70472bd7e91d960ec8fc9e555c49ab0af1c61f10b1f8ee8f05bf9e30) | 36519629 | status 1 |
| Setup: buyer approves 2800 micro-tUSDT | [0xe62a965f...8c93](https://testnet-explorer.hskchain.net/tx/0xe62a965f8c43cc6c42612f30be25f49c5d999b716525ed0e2a82c05ca7bd8c93) | 36519632 | status 1 |
| Retail market deployment (13 txs: tUSDT, pool, settlement, seeding) | listed in `reports/dual-market/retail-testnet-deployment.json` | 36518234 to 36518257 | all status 1. TODO: map each hash to its step |
| Institutional settlement deployment | [0xe892ca7d...9606e](https://testnet-explorer.hskchain.net/tx/0xe892ca7dcec3caa86f8abc05144cbbc1d9b5782831c72c00e3d048a7f969606e) | 36430972 | status 1 |
| Institutional settlement, event `Settled(bytes32,bytes32)` | [0xb67ca269...1dca1ac](https://testnet-explorer.hskchain.net/tx/0xb67ca2699f27cdd75376c04f10427541e5b715f94a9b83074e25531121dca1ac) | 36431008 | status 1 |

Full hashes are in the linked JSON files. The 13 deployment hashes are not repeated here.

### Addresses

| What | Address |
|---|---|
| `QuotedRetailSettlement` | [0xC475AeFe40ce3555135B14F1ff8f2a72D281a695](https://testnet-explorer.hskchain.net/address/0xC475AeFe40ce3555135B14F1ff8f2a72D281a695) |
| tUSDT (test-only token) | [0x23f4B4Fe3f83c4d9Bb835bEaAD949d35d8a87640](https://testnet-explorer.hskchain.net/address/0x23f4B4Fe3f83c4d9Bb835bEaAD949d35d8a87640) |
| WHSK / tUSDT pool (0.30%) | [0x7d20253128D0D64260371A38Ec6951eB38C042F1](https://testnet-explorer.hskchain.net/address/0x7d20253128D0D64260371A38Ec6951eB38C042F1) |
| WHSK (testnet) | [0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6](https://testnet-explorer.hskchain.net/address/0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6) |
| `InstitutionalSettlement` | [0xa38805EF6a8B43123DE7b1F9DC6aD7A99FC9EF4b](https://testnet-explorer.hskchain.net/address/0xa38805EF6a8B43123DE7b1F9DC6aD7A99FC9EF4b) |
| `InstitutionalDemo` (fixture, token seeding) | [0x9C0fC8F145B7436e7525AD944BF64f79d15A0103](https://testnet-explorer.hskchain.net/address/0x9C0fC8F145B7436e7525AD944BF64f79d15A0103) |

TODO: contract source verification status on the explorer is not recorded in the repo. Check and add.

### Retail result in numbers (units: micro-tUSDT, 1 tUSDT = 1,000,000)

| Side | Amount | Got or paid | DEX-only benchmark | Service fee |
|---|---|---|---|---|
| Seller | sold 0.012 WHSK | received 928 | would receive 906 | 35 |
| Buyer | bought 0.012 WHSK | paid 998 | would pay 1,021 | 35 |

The amounts are a few micro-tUSDT because the test pool is tiny. They show that the mechanism works. They do not show how much a user would save on a real market. In the JSON, `realizedSavings` is `null`: the table is a benchmark comparison, not a measured saving.

### Institutional result

The receipt in `reports/dual-market/institution-testnet-evidence.json` was re-read with read-only RPC calls (`transactionsSent: 0`). The deployed runtime code (4,126 bytes) matches a local build of the contract source (`runtimeMatches: true`).

### Check it yourself without running anything

1. Open the retail settlement tx link above. The status is Success at block 36520077.
2. Compare the balances in `reports/dual-market/retail-testnet-trade.json` (`blockBalancesBefore`, `blockBalancesAfter`) with the explorer token transfers.
3. Run the rehearsal below. It uses a local fork and broadcasts nothing.

## Quickstart

Needs Python 3.12, Node.js 22, Foundry and solc 0.8.26.

```sh
git clone https://github.com/THISISMYCOSMOS/hsk-dual-market.git && cd hsk-dual-market
make setup                                  # venv, npm ci, frontend build
ollama pull qwen3:1.7b                      # local model for the Copilot
LLM_PROVIDER=ollama make dev-fork           # backend + web app on a local mainnet fork
# open http://127.0.0.1:5189/               # local trade screen
# testnet receipts: build the web app with VITE_HSK_SETTLEMENT_CHAIN=133, open /#Execution%20History
.runtime/venv/bin/python -m scripts.demo.retail_testnet   # rehearsal on a local fork of 133, no broadcast
make test                                   # frontend build, browser tests, Python role tests
```

Quotes are read from `https://mainnet.hsk.xyz`. Testnet RPC is `https://testnet.hsk.xyz`. Never commit keys. The rehearsal uses fresh local wallets. TODO: verify these commands from a clean checkout and record the date and commit hash.

`retail_testnet.py --live` and `make institution-testnet` send real transactions on chain 133 from test wallets. Run them only with test wallets you control.

## How it works

1. **The AI drafts, the user confirms, the contract enforces.** The Copilot has read tools (pool state, activity, price impact, TWAP, route comparison, wallet, order) and one draft tool. It has no tool to register, sign, send or fill an order. "Apply to order" only edits the form. The user signs the order. The contract re-checks the terms on chain. If the pool moved since the quote, `QuotedRetailSettlement` reverts with `QuoteChanged`.
2. **A direct match must beat the DEX after costs.** The engine compares DEX-only, direct and hybrid (direct part plus DEX remainder) candidates. Each side needs a positive net saving of at least 1 micro-tUSDT and at least the minimum it signed. When no candidate qualifies, nothing settles.
3. **Quotes come from mainnet, settlement from testnet.** Quotes are read from the HSKSwap pool and Quoter on chain 177 (read-only). The repo records no verified liquid retail pool on chain 133, so it deploys its own test-only tUSDT and a seeded WHSK/tUSDT pool and settles there.
4. **Institutions sign a mandate.** The institution key signs an EIP-712 mandate (order commitment, side, total quantity, limit price, expiry, allowed counterparties). `InstitutionalSettlement` enforces signature, expiry, allowed counterparty, limit price, quantity match and no second settlement of the same order. The operator key deploys, seeds test tokens and pays gas. It cannot change these terms.
5. **A rule planner backs up the small model.** The server runs the same read tools from the user's stated terms when the model returns no valid tool call. The server prints the numbers from tool results. The model only picks which tool and which explanation.

## Status and limitations

What is verified (2026-12-03, branch `claude/testnet-retail-deploy`):

- Retail: one settlement on chain 133, `DIRECT_MATCH`, status 1.
- Institutional: one deployment and one settlement on chain 133, status 1, runtime code matches the source build.
- Tests: backend pytest 271 passed; Solidity 40 passed and 1 skipped; Playwright 34 of 35 passed (the failing spec cannot start its own backend outside the project's `.runtime` venv); `make test-fork`, `make test-authorized-fork` and `make institution-local` exit 0; frontend build passes. TODO: re-run on the submission commit.
- The testnet fixes (token pair, plan validity, 133 snapshot lag, "DEX 빼고", wallet proof for the demo account) each have a test that failed before the fix and passed after. The wallet balance display on chain 133 was checked in the browser only.

What is not true or not done:

- **Settlement on 133 is scripted.** `scripts/demo/retail_testnet.py` and `scripts/demo/institution.py` send the transactions. The web app shows the receipts. No order was settled on 133 end to end from the browser.
- **The market is tiny and test-only.** tUSDT is a test token. The pool is self-seeded with about 0.039 WHSK and 0.003 tUSDT. Amounts show the mechanism, not the size of a saving.
- **Quotes come from mainnet 177, read-only.** The 133 settlement uses its own pair. A mainnet deployment has not been done.
- **`realizedSavings` is `null`.** The 928 vs 906 and 998 vs 1,021 figures are benchmark comparisons.
- **The operator fee estimate is too low.** The service fee (35 + 35 micro-tUSDT) splits an estimate based on a 1 gwei base fee. The transaction paid about 2 gwei (operator debit 1,469,418,004,870,546 wei for 733,933 gas), so the operator's real gas cost, about 118 micro-tUSDT at the test price of 0.08, was above the 70 collected. This cost-model gap is not fixed.
- **Quote-to-settlement lag.** From this PC the quote-to-preflight time was about 9 s (6 blocks of 2 s), so the 133 path allows a 10-block tolerance. The tolerance is opt-in in the backend (default 0) and `retail_testnet.py` turns it on by default. Chain 177 is unchanged.
- **The Copilot leans on the rule planner.** With the local `qwen3:1.7b` on CPU, the model chose a tool in 1 of 5 checked turns. The server's rule planner chose the rest. Drafts were correct (SELL 1000 at 0.08) and no order was registered while drafting.
- **Institutional side is a prototype.** The order book is a simulated ledger. The counterparties B to E use server-generated test keys. The "Simulated TEE" gives no hardware isolation and no remote attestation. Orders on the institutional page are not settled on chain from the browser.
- **No mainnet deployment and no real institution integration.** See `docs/dual-market/MAINNET_READINESS.md` (overall verdict: PARTIAL).
- **Not audited.** Do not use with real funds.

## Team and license

- Team: TODO (names, roles, contact).
- Repository: https://github.com/THISISMYCOSMOS/hsk-dual-market
- License: TODO (no `LICENSE` file in the repo yet).
- Event and track: TODO.
- Acknowledgements: HashKey Chain docs and explorer, HSKSwap, Ollama, Foundry.

Recorded from commit: TODO (fill after the demo is recorded).

<!-- REVIEW NOTES -->
<!--
Claim -> source file (all paths relative to the repo worktree unless noted).
Not yet checked against a clean checkout. Items marked TODO in the body have no source.

Section order and GIF rules (hero <=10 s, step GIFs <=8 s, <=800 px, <8 MB, alt text = final frame, quickstart <=15 lines, no secrets in recordings)
  -> ../outputs/readme-research/exemplar-readmes.md (rubric, recommended order, GIF rules)
Patterns used (evidence table, trust-boundary sentence, honest limits, no working log)
  -> ../outputs/readme-research/similar-repos.md ("Patterns worth copying")

Pitch, "AI drafts / user confirms / contract enforces"
  -> docs/dual-market/OPTIMARKET-AI-COPILOT.md ("Apply to order only edits the form... no tool to register, send, fill"), docs/dual-market/EXECUTION.md (Testnet section: contract enforces signature, expiry, allowed counterparties, limit price, quantity, no re-settlement)
Copilot model qwen3:1.7b, local Ollama, 15 s pool refresh, collapsed pool block
  -> docs/dual-market/OPTIMARKET-AI-COPILOT.md, docs/dual-market/AI_AGENT_SPEC.md
Copilot tool list (pool state, activity, price impact, TWAP, route compare, wallet/order read, prepare_order)
  -> docs/dual-market/OPTIMARKET-AI-COPILOT.md (tools table)
"Model chose a tool in 1 of 5 turns", drafts SELL 1000 @ 0.08, zero registrations while drafting, rule planner
  -> outputs/페이블_검토_갱신_2026-12-03.md (Verification results); OPTIMARKET-AI-COPILOT.md ("MODEL_SELECTED_NO_TOOLS", server-chosen tools)
Streaming endpoint /agent/chat/stream
  -> docs/dual-market/OPTIMARKET-AI-COPILOT.md
Chat menu labels (New chat, Chat history, Expand chat, Collapse chat, Regenerate last reply), "Live order status", "Recent order updates", "Final order form conditions", confirm message text
  -> frontend/src/OrderChat.tsx (lines ~385-490)
Home page structure (Retail/Institutional nav, Market/Limit, "Order entry" card, "Market execution"/"Limit order", "Execution settings", "Local wallet setup", "Trade result", "Execution Route", footer status, Account button, "Previous settlement")
  -> frontend/src/DualMarket.tsx
Institution Orders/Funding tabs, "Account orders", "Settlement review", "Fill receipt", "Funding target", "Funding projection", "Agent review", "Institution account management"
  -> frontend/src/InstitutionalTrading.tsx
Six workspace tabs, page titles, header "HSK Smart Execution", "Settlement: HashKey Testnet 133", sidebar "HashKey Chain 177" / "Local engine 31337", hash routing (/#Execution%20History)
  -> frontend/src/main.tsx
"Order terms" (READ_ONLY), "Pre-trade review" -> frontend/src/Trade.tsx
"WHSK / USDT · 30-day volume", "Standing order scenarios", "Operating costs" (BACKTEST), "Fork settlement receipt", "Testnet settlement receipt" -> frontend/src/Reports.tsx
"Retail testnet settlement receipt" panel and its text -> frontend/src/Reports.tsx (RetailTestnetSettlement), frontend/src/main.tsx line ~202, frontend/public/evidence/retail-testnet.json.
  Committed together with this draft.
VITE_HSK_SETTLEMENT_CHAIN=133 opt-in; quotes stay on 177 read-only -> frontend/src/network.ts
Retail tx hash, block 36520077, status 1, gas 733,933, DIRECT_MATCH, setup txs and blocks, fills (928/906, 998/1021, fee 35/35), realizedSavings null, balances before/after, operatorDebitWei 1469418004870546
  -> reports/dual-market/retail-testnet-trade.json (same data in frontend/public/evidence/retail-testnet.json)
"about 2 gwei": 1469418004870546 / 733933 = 2.002e9 wei per gas (my arithmetic from the same file); "base fee 1 gwei estimate", "118 micro-tUSDT at 0.08", "70 collected", "not fixed"
  -> outputs/페이블_검토_갱신_2026-12-03.md (Corrections after Fable review); scripts/demo/retail_testnet.py comment ("~60-80 micro-tUSDT at 1 gwei")
Retail deployment: 13 txs, blocks 36518234-36518257, all status 1; tUSDT, pool, settlement, WHSK addresses; testPrice 0.08; 0.30% pool; seedWhskWei 4e16
  -> reports/dual-market/retail-testnet-deployment.json; shared/networks/settlement.json (133.retailTokens, pool, retailSettlement)
Pool "about 0.039 WHSK / 0.003 tUSDT"
  -> outputs/페이블_검토_갱신_2026-12-03.md; scripts/demo/retail_testnet.py comment (0.039 WHSK / 0.0031 tUSDT)
Institutional deployment tx/block, settlement tx/block, event Settled(bytes32,bytes32), contract addresses, runtimeBytes 4126, runtimeMatches true, transactionsSent 0
  -> reports/dual-market/institution-testnet-evidence.json (`diff -q` against frontend/public/evidence/institution-testnet.json reported no difference)
Institutional contract enforcement list; operator cannot change terms; counterparties B-E are server-generated test keys; Simulated TEE gives no hardware isolation -> docs/dual-market/EXECUTION.md
QuoteChanged revert, 10-block lag on 133 only, opt-in default 0, retail_testnet.py turns it on -> outputs/페이블_검토_갱신_2026-12-03.md (Fixed during this work #2, Corrections); scripts/demo/retail_testnet.py (HSK_TESTNET_SNAPSHOT_LAG_BLOCKS=10)
Net saving >= 1 micro-USDT and >= signed minimum; DEX-only / direct / hybrid candidates -> docs/dual-market/EXECUTION.md (개인 시장)
Tests: pytest 268 (before fixes 4-5, final pending), Solidity 40 passed/1 skipped, Playwright 35 (running), fixes 1/3/4 tests fail-before/pass-after, fix 6 browser-only
  -> outputs/페이블_검토_갱신_2026-12-03.md (Verification results, Corrections). I did not run any test.
Makefile targets (setup, dev-fork, test, test-fork, institution-testnet, test-institution-ui) -> Makefile
Ollama pull + LLM_PROVIDER=ollama make dev-fork -> docs/dual-market/OPTIMARKET-AI-COPILOT.md
Local URL http://127.0.0.1:5189/ ; Python 3.12, Node 22, Foundry, solc 0.8.26 -> README.md (section 7)
retail_testnet.py default = rehearsal on local fork, --live broadcasts; module path scripts.demo.retail_testnet -> scripts/demo/retail_testnet.py docstring; Makefile uses "-m scripts.demo.*" style for other demos (the exact invocation for retail_testnet is UNVERIFIED)
RPC URLs https://mainnet.hsk.xyz, https://testnet.hsk.xyz, explorer https://testnet-explorer.hskchain.net -> docs/dual-market/NETWORK_CONFIGURATION.md
React 19, viem, Vite -> frontend/package.json; Python backend with FastAPI app in backend/app/api/main.py (README says only "Python backend")
Contracts QuotedRetailSettlement, InstitutionalSettlement; Solidity 0.8.26 -> contracts/src listing; institution-testnet-evidence.json (build string)
MAINNET_READINESS verdict PARTIAL -> docs/dual-market/MAINNET_READINESS.md
Repo URL -> git remote origin (THISISMYCOSMOS/hsk-dual-market)
No LICENSE file -> `ls LICENSE*` returned nothing

Open TODOs: demo video URL, deck URL, team, license, event/track, explorer source-verification status, hash-to-step map for the 13 deployment txs, final test run counts, clean-checkout quickstart check (date + commit), commit hash for GIFs, how the 133 receipt view is built/served together with `make dev-fork` (only the vite env var is confirmed), "Copilot chat on 133" is not claimed.
Unchecked wording: step 1 answer label ("READ_ONLY"/mainnet) and step 3 "hover" actions in the GIF TODOs are plans, not verified UI behavior.
-->
