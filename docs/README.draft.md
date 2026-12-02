# HSK Dual-Market

Two traders with opposite orders on WHSK/USDT swap with each other when that beats the DEX quote after costs. Users sign the terms, a local AI copilot only drafts them, and the settlement contract enforces them on HashKey testnet (chain 133).

![The Retail testnet settlement receipt panel for tx 0x4513...b999 on chain 133: seller and buyer rows, each fill next to its DEX-only benchmark, and the explorer link](docs/media/01-receipt-133.png)

[Demo video (120 s)](reports/optimarket-demo-133/OptiMarket-Demo-133.mp4) | [Demo-wallet trade on chain 133](https://testnet-explorer.hskchain.net/tx/0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999) | [First trade on chain 133](https://testnet-explorer.hskchain.net/tx/0x2c784ec8d1b18df4538adf70458a911f617dd51ea154d6456fed520c327cf2e0) | [Institutional settlement on chain 133](https://testnet-explorer.hskchain.net/tx/0xb67ca2699f27cdd75376c04f10427541e5b715f94a9b83074e25531121dca1ac) | [Pitch deck](TODO-deck-url)

Status: hackathon prototype. Settlement on chain 133 is run by script and the web app shows the receipts. The numbers below are a mechanism proof on a tiny test pool, not a measured saving. Read [Status and limitations](#status-and-limitations) before you judge them.

## The result in one paragraph

In one transaction on chain 133 (block 36521165, status 1), a seller of 0.012 WHSK and a buyer of 0.012 WHSK were matched directly. After the service fee, the seller received **2.4% more** than the DEX-only quote for the same order (928 against 906 micro-tUSDT) and the buyer paid **2.2% less** (999 against 1,021). Each percentage is against that side's own DEX quote at the quote block. The pool is one we deployed and seeded ourselves, tUSDT is a test token, and `realizedSavings` is `null` in the evidence file. The result shows that the matching, the benchmark check and the on-chain enforcement work together. It does not show how much a user would save on a real market.

## Why it matters

- Opposite orders on the same pair each pay the DEX spread and price impact today. A direct match can give both sides a better price than the pool.
- A match is only worth settling if it beats the DEX for both sides after fees and gas. The service checks this off chain and the contract checks it again on chain, so a stale or wrong comparison cannot settle.
- An AI assistant in a trading screen is a risk. Here the Copilot has no tool that registers, signs, sends or fills an order.

## Proof at a glance

| Claim | Proof | Where |
|---|---|---|
| A retail direct match settled on chain 133 with the demo wallets | tx 0x4513...b999, block 36521165, gas 750,980 | [explorer](https://testnet-explorer.hskchain.net/tx/0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999), `reports/dual-market/retail-testnet-trade-demo.json` |
| The same flow worked once before with other test wallets | tx 0x2c78...f2e0, block 36520077 | [explorer](https://testnet-explorer.hskchain.net/tx/0x2c784ec8d1b18df4538adf70458a911f617dd51ea154d6456fed520c327cf2e0), `reports/dual-market/retail-testnet-trade.json` |
| An institutional mandate settled on chain 133 | tx 0xb67c...1ac, block 36431008, event `Settled` | [explorer](https://testnet-explorer.hskchain.net/tx/0xb67ca2699f27cdd75376c04f10427541e5b715f94a9b83074e25531121dca1ac), `reports/dual-market/institution-testnet-evidence.json` |
| Institutional bytecode matches the source build | `runtimeMatches: true`, 4,126 bytes, `transactionsSent: 0` | `reports/dual-market/institution-testnet-evidence.json` |
| You can recheck the demo trade without our code | read-only RPC recipe | [Recheck the demo trade](#recheck-the-demo-trade-with-read-only-rpc-calls) |
| Both recorded 133 trades reconcile | a test reads each evidence file: balance change at block N-1 to N equals the fills, each side beats its DEX quote, buyer paid minus seller received equals the two fees | `backend/tests/test_retail_testnet_evidence.py` |
| Every on-chain guard has a test that makes it refuse | 54 Solidity tests, 14 of them on the deployed `QuotedRetailSettlement` (quote moved after pricing: revert, balances unchanged) | [Guards and refusals](#guards-and-refusals) |
| The Copilot cannot act for the user | 29 refusal checks over 18 phrasings on both chat paths, plus 10 checks that allowed requests still pass: transfer, withdraw, approve, sign or place for the user, mainnet trade, another wallet's balance | `backend/tests/test_copilot_guardrails.py`, [USER-ACTION-GUARDRAILS.md](docs/dual-market/USER-ACTION-GUARDRAILS.md) |
| Each testnet bug fix is proven | every fix has a test that failed before the fix and passes after | [Status and limitations](#status-and-limitations) |

## What it does

- **Retail.** A WHSK seller and a WHSK buyer are matched directly. Each side is compared with the DEX-only result for the same amount, called the benchmark. A match settles only when both sides beat their benchmark by at least their signed minimum.
- **Institutional.** An institution signs a mandate (side, quantity, limit price, expiry, allowed counterparties). `InstitutionalSettlement` checks the mandate and each counterparty signature on chain.
- **Copilot.** A local model (Ollama, `qwen3:1.7b`, plus `qwen2.5:3b` for drafts) answers pool questions with read-only tools and drafts order fields. The user confirms the fields and signs.

## How HashKey Chain is used

The project uses two HashKey networks for different jobs and one local network for browser tests.

| | Mainnet 177 | Testnet 133 | Local 31337 |
|---|---|---|---|
| Job | Read-only market data for the Copilot | Settlement and all on-chain proof | Fork or mock for browser flows and tests |
| RPC | `https://mainnet.hsk.xyz` | `https://testnet.hsk.xyz` | Anvil (local) |
| Explorer | https://hsk.blockscout.com | https://testnet-explorer.hskchain.net | none |
| What we read or deploy | HSKSwap WHSK/USDT 0.30% pool, QuoterV2, Factory, GasPriceOracle | Our `QuotedRetailSettlement`, test-only tUSDT, a seeded WHSK/tUSDT pool, `InstitutionalSettlement` | Fork of 177 (block 30,592,078 for fixtures) |
| Writes | None | Script transactions from test wallets | Local only |

Details by network.

**Mainnet 177, read-only.** The Copilot tools read the HSKSwap pool and QuoterV2 and pin each reading to a block. Nothing is sent to chain 177.

| Item | Address (chain 177) |
|---|---|
| WHSK | `0xB210D2120d57b758EE163cFfb43e73728c471Cf1` |
| USDT | `0xF1B50eD67A9e2CC94Ad3c477779E2d4cBfFf9029` |
| WHSK/USDT pool (HSKSwap, 0.30%) | `0x4ff515761864e7838B0AdB8b5b2B8B7A068905dC` |
| QuoterV2 | `0x603f70466fDdbE3F238220B9a74FFF419a2BbFDD` |
| SwapRouter02 | `0x2c16f75b95Cf1390c328aB70e2CEE7f4b80bD8F3` |
| GasPriceOracle (predeploy) | `0x420000000000000000000000000000000000000F` |

Source: `config/network/mainnet.json`, `shared/networks/settlement.json`. The same code also has a mainnet execution path, off by default (`HSK_ENABLE_MAINNET_TRADING`) and never used. No settlement contract is deployed on 177.

**Testnet 133, settlement.** The retail trade on 133 does not use the mainnet pool. We found no verified liquid retail pool on 133, so we deployed a test market and settle there. The benchmark for a 133 trade is the 133 QuoterV2 quote on our own pool, read at a pinned block.

| Item | Address (chain 133) |
|---|---|
| `QuotedRetailSettlement` | [`0xC475AeFe40ce3555135B14F1ff8f2a72D281a695`](https://testnet-explorer.hskchain.net/address/0xC475AeFe40ce3555135B14F1ff8f2a72D281a695) |
| tUSDT (test-only token, minter-only) | [`0x23f4B4Fe3f83c4d9Bb835bEaAD949d35d8a87640`](https://testnet-explorer.hskchain.net/address/0x23f4B4Fe3f83c4d9Bb835bEaAD949d35d8a87640) |
| WHSK/tUSDT pool (0.30%, seeded by us) | [`0x7d20253128D0D64260371A38Ec6951eB38C042F1`](https://testnet-explorer.hskchain.net/address/0x7d20253128D0D64260371A38Ec6951eB38C042F1) |
| WHSK (testnet) | [`0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6`](https://testnet-explorer.hskchain.net/address/0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6) |
| SwapRouter / QuoterV2 on 133 | `0xa6914E66690c6794244B5f66a09eAEbf66254237` / `0x73820d9eE5Bf1BfcD429580320FC7A374E8fa1cC` (deployer not recorded in this repo; addresses from `scripts/integration/plan_retail_testnet.py`) |
| `InstitutionalSettlement` | [`0xa38805EF6a8B43123DE7b1F9DC6aD7A99FC9EF4b`](https://testnet-explorer.hskchain.net/address/0xa38805EF6a8B43123DE7b1F9DC6aD7A99FC9EF4b) |
| `InstitutionalDemo` (fixture, test-token seeding) | [`0x9C0fC8F145B7436e7525AD944BF64f79d15A0103`](https://testnet-explorer.hskchain.net/address/0x9C0fC8F145B7436e7525AD944BF64f79d15A0103) |
| Operator and deployer (retail) | `0x82E842F3e91C8d8A29A31fCdd452Dd52733f1Ea4` |

**How a 133 settlement uses the chain.**

1. The backend reads the 133 QuoterV2 at the head block and prices the operator's gas from `gas units x base fee` plus `getOperatorFee` and `getL1Fee` of the GasPriceOracle, read at the quote block.
2. `preflight` simulates the exact transaction with `eth_call` at the current head (on 177 that must be the quote block; on 133 the quote block may be up to 10 blocks older), estimates its gas with `eth_estimateGas`, and re-checks the head before returning.
3. The operator sends `settleQuoted(plan, benchmarks)`. The contract re-reads the quotes at inclusion and reverts with `QuoteChanged` if any benchmark moved.
4. The contract moves tokens, pays the service fee and emits `PlanResult`, `OrderFilled` and `DirectTrade` (or `DexTrade` for a DEX leg).
5. The backend reads the receipt, checks the events against the plan and records balances at block N-1 and block N.

On 133 the quote-to-preflight path allows up to 10 blocks of lag because the public RPC is slow (see limitations). On 177 the quote block must still be the head.

## Demo walkthrough

Each image is a scene of the [demo video](reports/optimarket-demo-133/OptiMarket-Demo-133.mp4) (English subtitles in `reports/optimarket-demo-133/English.srt`, cut list in `Timeline.md`). The text under each heading is enough without the image. Steps 1 to 3 run on the local mock engine; steps 4 to 6 are chain 133.

### 1. Ask the Copilot about the pool (video 0:05-0:18)

The chat panel on the Retail page answers a pool question with tools that read chain 177. The local model (`hsk-trade-cpu`, Ollama) picked the pool tools itself; about 14 s of model wait is cut from the video. The opened "Sources" block shows Network "HashKey Chain Mainnet", Chain ID 177, the pool address and block 30941311.

![The question is typed into the chat panel; the answer arrives and the Sources block opens: HashKey Chain Mainnet, chain ID 177, pool 0x4ff5...05dc, block 30941311](docs/media/copilot-pool.gif)

### 2. Draft an order, confirm the fields (video 0:18-0:36)

The user asks for "sell 1,000 WHSK, minimum 0.08". The Copilot returns a draft (side SELL, quantity 1000, limit price 0.08). After the user confirms it, only the form changes ("Changes applied to the order form. Review the order before signing."). No order is registered and nothing is signed.

![The draft card lists SELL, 1000, 0.08; the user confirms and the order form's minimum sale price becomes 0.08](docs/media/draft-apply.gif)

### 3. Nothing beats the DEX, so nothing settles (video 0:36-0:44)

For this step the quantity is changed to 10 WHSK on screen. The mock engine adds a synthetic counter-order to every Market quote, and at 1,000 WHSK that counter-order makes a direct route look better, which would not show this case. At 10 WHSK the card shows 0 USDT net savings, "Original route estimate · Quote only", 100% DEX, and the footer reads "Original route priced". The order does not settle.

![The Trade result card for SELL 10 WHSK: 0 USDT net savings, original route estimate 0.80454 USDT, 100% DEX](docs/media/04-dex-only.png)

### 4. Settle a separate 0.012 WHSK order on chain 133 (video 0:44-1:02)

The settlement uses a separate 0.012 WHSK test order, not the draft above. `retail_testnet.py --live` ran once with the demo wallets; the video replays its recorded output (setup txs and the report block are collapsed) and says so on screen.

![Recorded terminal output: settlementTx 0x4513...b999, receiptStatus 1, block 36521165, route DIRECT_MATCH](docs/media/05-settle-terminal.png)

### 5. Read the receipt in the app, then on the explorer (video 1:02-1:44)

Open `/#Execution%20History` in the 133 build. "Retail testnet settlement receipt" (the image at the top of this file) shows the tx, block, route (`DIRECT_MATCH`), both fills against their benchmark, the service fee and the operator gas. The note under the table says the amounts show how the match settles, not the size of a real saving. The tx hash opens the explorer.

![The receipt card; clicking its tx link opens the explorer page for 0x4513...b999 with status Success and block 36521165](docs/media/receipt-to-explorer.gif)

On the explorer's Token transfers tab the same transaction moves 0.012 WHSK from the seller and 0.000999 tUSDT from the buyer into the settlement contract, which pays 0.000928 tUSDT to the seller, the WHSK to the buyer and the two service fees to the fee recipient.

### 6. Institutional receipt (video 1:44-1:52)

The "Testnet settlement receipt" panel on the same tab shows the institutional settlement on 133: block 36431008, the `Settled` event, the order commitment, and that the deployed code matches the compiled source. It was settled by `scripts/demo/institution.py`; the order was not placed from this page.

![The institutional Testnet settlement receipt: tx 0xb67c...1ac, block 36431008, Success, Settled(bytes32,bytes32), deployed code matches the compiled source](docs/media/08-institution-receipt.png)

## Screen structure

Names below are labels in the UI. The home page (`/`, "HSK Dual-Market") has a **Retail** and **Institutional** switch. Retail has "Order entry" (**Market** or **Limit**, side, quantity, "Execution settings", "Local wallet setup"), "Trade result" ("Execution Route" with DEX, direct and hybrid candidates, tx hash, balances) and the chat panel ("HashKey Chain pool", "Live order status", "Final order form conditions"). Institutional has an **Account** button with tabs **Orders** ("Settlement review", "Fill receipt") and **Funding**.

The workspace (`/#<tab>`, "HSK Smart Execution") has the tabs Trade, Orderbook, Agent Activity, **Execution History**, Analytics & Verification and Order Entry. Execution History holds "Fork settlement receipt", "Retail testnet settlement receipt" and "Testnet settlement receipt" (institutional). The header shows "Settlement: HashKey Testnet 133" when the app is built with `VITE_HSK_SETTLEMENT_CHAIN=133`. The two testnet receipt cards read static files in `frontend/public/evidence/`.

## Architecture

```mermaid
flowchart LR
    U[User wallet] -->|signs order: policy + settlement messages| W[Web app<br/>React + viem]
    W -->|chat, orders| B[Python backend<br/>matching, route comparison,<br/>Copilot tools]
    B -->|local inference| M[Ollama<br/>qwen3:1.7b, qwen2.5:3b]
    B -->|read-only pool and quotes| MN[(HashKey mainnet 177<br/>HSKSwap pool, QuoterV2)]
    B -->|benchmark quote at pinned block| T[(Testnet 133<br/>seeded pool, QuoterV2)]
    O[Operator script<br/>retail_testnet.py] -->|settleQuoted tx| C[QuotedRetailSettlement<br/>chain 133]
    I[Operator script<br/>institution.py] -->|settle tx| IS[InstitutionalSettlement<br/>chain 133]
    C --> E[Explorer]
    IS --> E
    W -->|receipts from JSON evidence| E
```

The web app reads evidence files and links to the explorer. The operator scripts send the settlement transactions. The browser does not send them.

| Component | Path | Role |
|---|---|---|
| Web app | `frontend/src` | Order screens, chat panel, receipt views. React 19, viem, Vite. |
| Backend | `backend/app` | Order book, matching and route comparison (`optimizer/search.py`), execution plan builder and preflight (`execution/settlement.py`, `execution/authorized.py`), Copilot (`agent/`), streaming chat at `/agent/chat/stream`. |
| Contracts | `contracts/src` | `QuotedRetailSettlement` (extends `Settlement`), `InstitutionalSettlement`. Solidity 0.8.26, Foundry. |
| Operator scripts | `scripts/demo` | `retail_testnet.py`, `institution.py` |
| Local model | Ollama | `qwen3:1.7b` and `qwen2.5:3b` on the user's machine |

## Data structures

### 1. The signed order (backend `Order`)

`backend/app/schemas/orders.py`. The model forbids extra fields and is frozen and strict. Quantities and limits are decimal strings of raw integers, at most `2^256 - 1`.

| Field | Type and unit | Meaning |
|---|---|---|
| `maker` | address | Wallet that signs and owns the order |
| `tokenIn`, `tokenOut` | address | Must form a registered (WHSK, USDT) pair |
| `kind` | `EXACT_IN` or `EXACT_OUT` | `EXACT_IN` sells a fixed WHSK amount. `EXACT_OUT` buys a fixed WHSK amount. |
| `fixedAmount` | raw string, WHSK wei (18 decimals) | The fixed WHSK quantity. 0.012 WHSK is `"12000000000000000"`. |
| `limitAmount` | raw string, micro-USDT (1 USDT = 1,000,000) | Sell: minimum cash to receive. Buy: maximum cash to spend. |
| `nonce` | raw string | One nonce binds to one order hash |
| `expiry` | raw string, unix seconds | Zero is refused |
| `timing` | `IMMEDIATE` or `LIMIT` | Maps to `immediate` on chain |
| `allowPartial`, `allowDex`, `allowFallback` | bool | `allowFallback` requires `allowDex` |
| `priority` | `SAVINGS` or `SPEED` | Maps to `executionPriority` 0 or 1 |
| `maxCost` | raw string, micro-USDT | Cap on the operator cost charged to this order. Only in the policy message. |
| `maxServiceFee` | raw string, micro-USDT, optional | Maps to `maxFeeAmount` on chain |
| `minSaving` | raw string, micro-USDT | Minimum improvement over the DEX benchmark. The engine uses at least 1. |
| `allowAutoExecution` | bool, optional | `false` blocks automatic execution |

Orders used by `scripts/demo/retail_testnet.py` (the evidence JSON does not store them):

| | Seller | Buyer |
|---|---|---|
| `kind` | `EXACT_IN` | `EXACT_OUT` |
| `fixedAmount` | `"12000000000000000"` (0.012 WHSK) | `"12000000000000000"` |
| `limitAmount` | `"720"` (at least 0.00072 tUSDT) | `"1200"` (at most 0.0012 tUSDT) |
| `timing`, `allowDex` | `IMMEDIATE`, `true` | `LIMIT`, `false` |
| `maxCost`, `maxServiceFee`, `minSaving` | `"200"`, `"200"`, `"1"` | `"200"`, `"200"`, `"1"` |

### 2. The two EIP-712 messages per order

`messages()` in `backend/app/execution/authorized.py` builds both. The wallet signs each.

| | Policy message | Settlement message |
|---|---|---|
| Domain | name `HSK Dual-Market Policy`, version `1`, chain 133 or 177, verifying contract = settlement contract | name `HSK Smart Execution`, version `1`, same chain and contract |
| Primary type | `SandboxOrder` with the backend fields above, plus `maxServiceFee` and `allowAutoExecution` | `Order` with the 18 Solidity fields below |
| Checked by | The backend, before it builds a plan | The contract, with `ecrecover`, on every fill |

On-chain `Order` (`contracts/src/OrderValidation.sol`) and its source:

| On-chain field | From backend field |
|---|---|
| `owner`, `recipient` | `maker` (recipient is the maker) |
| `tokenIn`, `tokenOut` | same |
| `orderKind` | 0 for `EXACT_IN`, 1 for `EXACT_OUT` |
| `amountIn`, `amountOut` | sell: (`fixedAmount`, `limitAmount`). Buy: (`limitAmount`, `fixedAmount`) |
| `validAfter`, `deadline` | 0, `expiry` |
| `nonce` | same |
| `partiallyFillable`, `allowDexFallback` | `allowPartial`, `allowFallback` |
| `executionPriority` | 1 if `SPEED`, else 0 |
| `maxFeeAmount`, `minImprovementAmount` | `maxServiceFee`, `minSaving` |
| `allowedExecutor` | the operator address, so only the operator can settle it |
| `allowDex`, `immediate` | `allowDex`, `timing == IMMEDIATE` |

The order id used in the evidence files is the EIP-712 digest of this `Order`. The institutional contract uses a different message, `Mandate` (domain `HSK Institutional Settlement`): `intent`, `institution`, `asset`, `cashToken`, `buysAsset`, `qty`, `limitPrice`, `expiry`, `counterparties[]`. Each counterparty also signs the exact fills with `personal_sign`.

### 3. The execution plan sent to the contract

`ExecutionPlan` in `contracts/src/Settlement.sol`, built by `build()` in `backend/app/execution/settlement.py`.

| Field | Meaning |
|---|---|
| `planId` | `keccak(contract address, quote block hash, encoded plan)`. Stored in `executedPlan`, so a plan runs once. |
| `executionDeadline` | Unix seconds: the smallest of the authorization expiry, now + 30 s and every order deadline |
| `legs[]` (1 to 8) | Each leg: `signedOrder`, `directWHSK`, `directUSDT`, `feeUSDT`. Leg 0 is the primary order. |
| `dexWHSK`, `dexCashLimit` | WHSK sent to the DEX for the remainder and the bound on its cash side. Both zero or both set. |
| `tryFallback` | Reserved. Always `false`. Never authorizes another trade. |

`settleQuoted(plan, benchmarks[])` adds one DEX benchmark per leg (micro-USDT). The contract recomputes each quote and reverts with `QuoteChanged` on any difference.

### 4. Route candidates

`compare()` in `backend/app/optimizer/search.py` returns a list of candidates and a `selected` one (schema in `backend/app/schemas/results.py`).

| Candidate `kind` | Meaning |
|---|---|
| `DEX_ONLY` | The benchmark: the whole order through the DEX. Reference only, never executed by a plan. |
| `DIRECT_MATCH` | The whole order is matched with one opposite order |
| `HYBRID_MATCH` | A direct part plus a DEX remainder in the same transaction |
| `MULTI_ORDER_MATCH`, `PARTIAL_AND_KEEP`, `VALID_DEX_ROUTE` | Several opposite orders, a partial direct match with the rest kept open, and an alternative DEX route |

| Candidate field | Meaning |
|---|---|
| `fixedFilled`, `remaining`, `dexFixed` | WHSK raw amounts: matched, left open, sent to the DEX |
| `eligible`, `reason` | Eligible, or why not: `REFERENCE_ONLY`, `DEX_PERMISSION`, `ORDER_LIMIT`, `INSUFFICIENT_SAVING`, `ZERO_QUOTE`, `COST_BOUND_UNKNOWN` |
| `fills[]` | `orderId`, `fixed`, `cash` for each opposite order |
| `savings[]` | Per order: `gross`, `dexGross` (the benchmark), `conservativeSaving`, `costs`, `costSummary`. All micro-USDT. |
| `feeLower`, `feeUpper`, `operatorCostBound`, `operatorNetAtBound` | Service fee range and the operator's cost bound |

A candidate is eligible when its conservative saving is at least `max(1, minSaving)` and it stays inside the signed limits and cost caps. `build()` refuses `DEX_ONLY` and `VALID_DEX_ROUTE` as plans.

### 5. Evidence JSON files

| File | What it records | Key fields |
|---|---|---|
| `reports/dual-market/retail-testnet-trade-demo.json` | The demo-wallet trade (the one in the app card and the video) | `settlementTx`, `block`, `gasUsed`, `operatorDebitWei`, `route`, `report.fills`, `report.blockBalancesBefore/After` |
| `reports/dual-market/retail-testnet-trade.json` | The first trade, with labeled setup txs | same, plus `setupTxs[].step`, `note` |
| `reports/dual-market/retail-testnet-deployment.json` | The retail test market deployment | `contracts`, `settlementRuntimeKeccak`, `testPrice`, `seedWhskWei`, `transactions[]` (13) |
| `reports/dual-market/institution-testnet-evidence.json` | The institutional deployment and settlement, re-read by RPC | `deployment`, `settlement.event`, `intentCommitment`, `codeHash`, `runtimeBytes`, `runtimeMatches`, `verification.transactionsSent` |
| `reports/dual-market/testnet-retail-validation-20261203.md` and `.json` | Integration validation run (local fork and mock ledger, real Ollama path) | test commands and outputs, Copilot turns, scenarios |
| `shared/networks/settlement.json` | Contract and token addresses per chain | `177.retail`, `133.retailTokens`, `133.retailSettlement`, `133.pool` |
| `config/network/mainnet.json` | Mainnet RPC, explorer, addresses, reference block | `rpc`, `addresses`, `reference_block` |
| `frontend/public/evidence/retail-testnet.json`, `institution-testnet.json` | Copies the web app reads. Both are identical to the `reports/` files they mirror. | |

Excerpt from `retail-testnet-trade-demo.json` (hashes shortened with `...`; amounts are raw strings):

```jsonc
{
  "evidence": "TESTNET_133",
  "chainId": 133,
  "contract": "0xC475AeFe40ce3555135B14F1ff8f2a72D281a695",   // QuotedRetailSettlement
  "operator": "0x82E842F3e91C8d8A29A31fCdd452Dd52733f1Ea4",
  "seller": "0x09EF4cA0ce17924e7d274f1A4F5a5d374C90256D",
  "buyer": "0xe40097B59436E77C1b1D9F955aBa8dEb0C7E3985",
  "setupTxs": [ /* 4 txs, blocks 36521124 to 36521133, no step labels in this file */ ],
  "settlementTx": "0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999",
  "receiptStatus": 1, "block": 36521165,
  "gasUsed": 750980,
  "operatorDebitWei": "1503512932881415",     // operator balance before minus after, incl. L1 and operator fee
  "route": "DIRECT_MATCH",
  "estimate": 868249,                          // eth_estimateGas at preflight
  "report": {
    "status": "Confirmed",
    "l2GasWei": "1503461960000000",            // gasUsed x effectiveGasPrice (2.002 gwei)
    "fills": {
      "0x9a0cd752...bf411e76": {               // seller order digest
        "spent": "12000000000000000",          // WHSK wei
        "received": "928",                     // micro-tUSDT, after the fee
        "feeUSDT": "36", "benchmarkUSDT": "906", "cumulativeWHSK": "12000000000000000"
      },
      "0xd3415e58...ed49c6": {                 // buyer order digest
        "spent": "999",                        // micro-tUSDT, including the fee
        "received": "12000000000000000",
        "feeUSDT": "35", "benchmarkUSDT": "1021", "cumulativeWHSK": "12000000000000000"
      }
    },
    "realizedSavings": null,                   // not measured
    "tokenOrder": ["WHSK", "USDT"],
    "blockBalancesBefore": [[12000000000000000, 0], [0, 1000000]],        // [seller, buyer] x [WHSK wei, micro-tUSDT]
    "blockBalancesAfter":  [[0, 928], [12000000000000000, 999001]]
  }
}
```

## On-chain proof on HashKey testnet 133

All rows come from the JSON files above. Explorer: https://testnet-explorer.hskchain.net.

### Transactions

| What | Tx | Block | Result |
|---|---|---|---|
| Retail settlement, `DIRECT_MATCH`, demo wallets | [0x45134008...b999](https://testnet-explorer.hskchain.net/tx/0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999) | 36521165 | status 1, gas used 750,980 |
| Demo trade setup (4 txs, steps unlabeled in the file) | `setupTxs` in `retail-testnet-trade-demo.json` | 36521124 to 36521133 | all status 1 |
| Retail settlement, `DIRECT_MATCH`, first wallets | [0x2c784ec8...f2e0](https://testnet-explorer.hskchain.net/tx/0x2c784ec8d1b18df4538adf70458a911f617dd51ea154d6456fed520c327cf2e0) | 36520077 | status 1, gas used 733,933 |
| First trade setup (4 txs: operator gas top-up of 0.002 HSK, seller wrap of 0.012 HSK, seller approval, buyer approval of 2,800 micro-tUSDT) | `setupTxs[]` in `retail-testnet-trade.json`, e.g. [0xd92dcd63...1324](https://testnet-explorer.hskchain.net/tx/0xd92dcd635eb384b117d209aa491295a6ec705d1cda50c2d1b217678d7a741324) | 36519623 to 36519632 | all status 1 |
| Retail market deployment (13 txs: tUSDT, pool, settlement, seeding) | `transactions[]` in `retail-testnet-deployment.json` | 36518234 to 36518257 | all status 1. In order: create TestUSDT, create SeedLiquidity, mint tUSDT, wrap HSK, create pool, initialize pool, approve WHSK, approve tUSDT, provide liquidity, three tUSDT transfers, create `QuotedRetailSettlement` (`contracts/broadcast/DeployRetailTestnet.s.sol/133/run-latest.json`) |
| Institutional settlement deployment | [0xe892ca7d...606e](https://testnet-explorer.hskchain.net/tx/0xe892ca7dcec3caa86f8abc05144cbbc1d9b5782831c72c00e3d048a7f969606e) | 36430972 | status 1 |
| Institutional settlement, event `Settled(bytes32,bytes32)` | [0xb67ca269...1ac](https://testnet-explorer.hskchain.net/tx/0xb67ca2699f27cdd75376c04f10427541e5b715f94a9b83074e25531121dca1ac) | 36431008 | status 1 |

The first trade's setup txs came from a first `--live` attempt that stopped before settlement (`NO_BETTER_ROUTE` at other sizes). The rerun reused them (`note` in `retail-testnet-trade.json`).

### Retail result in numbers (micro-tUSDT, 1 tUSDT = 1,000,000)

Demo-wallet trade, block 36521165:

| Side | Amount | Got or paid | DEX-only benchmark | Difference | Against the benchmark | Service fee |
|---|---|---|---|---|---|---|
| Seller | sold 0.012 WHSK | received 928 | would receive 906 | +22 | +2.4% | 36 |
| Buyer | bought 0.012 WHSK | paid 999 | would pay 1,021 | 22 less | -2.2% | 35 |

First trade, block 36520077: seller received 928 against 906 (+2.4%), buyer paid 998 against 1,021 (-2.3%), service fee 35 and 35.

Where the gap went: the DEX quotes for buying and selling the same 0.012 WHSK were 115 apart (1,021 - 906). The direct match settled both sides at 964. The two users kept 44 of the 115 (22 each) and the service fee took 71.

How to read these figures:

- They are a mechanism proof. The seeded pool is tiny, so each amount is a few hundred micro-tUSDT and most of the 115 gap is price impact on our own thin pool; the 2.4% and 2.2% do not carry over to a real market. For what the same comparison looks like on the mainnet pool at larger sizes, see the [FAQ](#faq). They show that the match, the benchmark check and the contract work together on chain 133.
- They are not a measured saving. `realizedSavings` is `null`. The table compares two quotes taken at the same block, not what the user would have got on a live DEX.
- At this size the trade is not economic: operator gas was about 120 micro-tUSDT, more than the 71 collected in fees and the 44 the two users gained together. See [Status and limitations](#status-and-limitations).

### Institutional result

The receipt in `reports/dual-market/institution-testnet-evidence.json` was re-read with read-only RPC calls (`transactionsSent: 0`). The deployed runtime code (4,126 bytes) matches a local build of the contract source (`runtimeMatches: true`). The build used `forge build --offline` with Solidity 0.8.26, Paris EVM, optimizer 200 runs, via IR. The file records the method: simulate contract creation with `eth_call` at the settlement block and compare the full result with `eth_getCode`.

### Explorer source verification: not verified

The four contracts on 133 are **not source-verified on the explorer**. A read of the explorer API on 2026-12-03 returned `is_verified: false` for `QuotedRetailSettlement`, `InstitutionalSettlement` and the WHSK/tUSDT pool. tUSDT shows only a name. Instead:

- Institutional: the byte-for-byte bytecode comparison above.
- Retail: no equivalent comparison is recorded. The backend refuses a deployment whose code hash differs from the pinned `0x31dd2b4c047051b24f134cd6d89abe42b3f8674ba967b9945ee34e0d093e6a31` (`admit_market`). This pins the bytecode we deployed. It does not prove the source. TODO: run the same comparison for `QuotedRetailSettlement`, or verify the source on the explorer.

### Recheck the demo trade with read-only RPC calls

These calls send no transaction. They read balances of the two demo wallets at block 36521164 (`0x22d44cc`) and 36521165 (`0x22d44cd`) and the receipt of the settlement tx. Needs `curl` and `python3`.

```sh
RPC=https://testnet.hsk.xyz
bal() { curl -s -X POST $RPC -H 'content-type: application/json' --data \
  "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"eth_call\",\"params\":[{\"to\":\"$1\",\"data\":\"0x70a08231000000000000000000000000${2#0x}\"},\"$3\"]}" \
  | python3 -c "import sys,json;print(int(json.load(sys.stdin)['result'],16))"; }
WHSK=0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6; TUSDT=0x23f4B4Fe3f83c4d9Bb835bEaAD949d35d8a87640
for who in 0x09EF4cA0ce17924e7d274f1A4F5a5d374C90256D 0xe40097B59436E77C1b1D9F955aBa8dEb0C7E3985; do
  for blk in 0x22d44cc 0x22d44cd; do echo $who $blk WHSK=$(bal $WHSK $who $blk) tUSDT=$(bal $TUSDT $who $blk); done
done
```

Expected output, which matches `blockBalancesBefore` and `blockBalancesAfter` in the evidence file:

| Wallet | Block | WHSK (wei) | tUSDT (micro) |
|---|---|---|---|
| Seller `0x09EF...256D` | 36521164 | 12000000000000000 | 0 |
| Seller | 36521165 | 0 | 928 |
| Buyer `0xe400...3985` | 36521164 | 0 | 1000000 |
| Buyer | 36521165 | 12000000000000000 | 999001 |

Check: the seller gains 928 and the buyer pays 999. The difference of 71 is the service fee (36 + 35), which goes to the fee recipient. For the receipt, call `eth_getTransactionReceipt` for `0x4513...b999`: `status` is `0x1`, `to` is the settlement contract, `gasUsed` is 750,980. This recipe was run once on 2026-12-03 and returned the values above.

Read-only check of the deployment itself (market addresses, operator, code hash), from the repository root after `forge build --offline --root contracts --quiet`:

```sh
.runtime/venv/bin/python -m scripts.integration.check_retail_testnet 0xC475AeFe40ce3555135B14F1ff8f2a72D281a695 0x82E842F3e91C8d8A29A31fCdd452Dd52733f1Ea4 0x31dd2b4c047051b24f134cd6d89abe42b3f8674ba967b9945ee34e0d093e6a31
```

It calls `admit_market` against `https://testnet.hsk.xyz` and prints the chain, contract, WHSK and tUSDT addresses (run 2026-12-03, about 14 s).

## Guards and refusals

Where each guard is enforced and which test shows it refusing. **No refusal transaction was sent on chain 133.** Every refusal below is shown by a Solidity test, a Python test or a fork run, not by an on-chain revert.

| Guard | Enforced in | Failure | Test |
|---|---|---|---|
| Only the operator settles, not when paused or re-entered | `Settlement.settle` | `Forbidden` | `testInvalidMarketRecipientOperatorAndPause` |
| A plan id settles once | `Settlement.settle` | `InvalidPlan` | `testPartialMultiAndReplay` |
| Order signature must recover to the owner (the length and high-s branches have no test yet) | `OrderValidation._validate` | `InvalidSignature` | `testSignatureDomains` (wrong chain, wrong contract, tampered field) |
| Order must be active (valid window, not cancelled, nonce bound) | `OrderValidation._validate` | `InactiveOrder` | `testExpiryAndCancellation`, `testBoundNonceAndFutureOrder` |
| Fill cannot exceed the remaining signed quantity, and partial fills need permission | `OrderValidation._validate` | `FillLimit` | `testPartialDisabledAndFeeCap` |
| Service fee at most the signed fee cap for the filled share | `Settlement._settle` | `FeeLimit` | `testPartialDisabledAndFeeCap` |
| Only the signed executor settles | `OrderValidation._validate` | `InvalidOrder` | `testSignedExecutorAndResidualPermission` |
| Price limit and minimum improvement over the DEX benchmark. If a side does not beat its benchmark, nothing settles and no funds move. | `Settlement._acceptable`, `_payout` | `NoTrade` result (a `PriceLimit` revert exists in `Settlement.sol`, but no test asserts it) | `testHardPriceLimit`, `testRetainsPreExistingBalancesAndHonorsImprovementFloor`, `testNoTradeAndFallbackPolicy` |
| A failed DEX leg reverts the whole transaction | `DexAdapter._swap` | revert | `testAtomicRouterFailure` |
| Quote moved between comparison and inclusion, or a wrong pinned DEX limit | `QuotedRetailSettlement.settleQuoted` | `QuoteChanged` | `testQuoteChangedOnPrimaryLegReverts`, `testQuoteChangedOnCounterpartyLegReverts`, `testQuoteChangedOnHybridPlanReverts`, `testWrongDexCashLimitOnHybridReverts` (balances and fills unchanged) |
| `settleQuoted` caller, benchmark count and leg limit | `QuotedRetailSettlement.settleQuoted` | `InvalidPlan` | `testNonOperatorCallerReverts`, `testFewerBenchmarksThanLegsReverts`, `testMoreBenchmarksThanLegsReverts`, `testNineLegsReverts` |
| Institution's limit price (floor for a sale, ceiling for a purchase) | `InstitutionalSettlement.settle` | `LimitPriceBreached` | `testLimitBreachReverts`, `testFillPriceBelowSignedFloorReverts`, `testBuyCeilingIsEnforced` |
| Filled quantity equals the signed quantity | `InstitutionalSettlement.settle` | `QuantityMismatch` | `testQuantityMismatchReverts`, `testFilledQuantityMustEqualSignedQuantity` |
| Counterparty must be on the signed list | `InstitutionalSettlement.settle` | `CounterpartyNotPermitted` | `testUnpermittedCounterpartyReverts`, `testUnapprovedCounterpartyReverts` |
| Forged or operator-made signatures | `InstitutionalSettlement.verify` | `Unauthorized` | `testForgedCounterpartySignatureReverts`, `testOperatorCannotLowerSignedFloor`, `testOperatorKeyCannotAuthorizeInstitution` |
| Expired mandate | `InstitutionalSettlement.settle` | `Expired` | `testExpiredMandateReverts` |
| One mandate settles once | `InstitutionalSettlement.settle` | `InvalidBatch` | `testSameIntentCannotSettleTwiceWithOtherFills` |
| Stale quote block (backend) | `preflight` | `STALE_SNAPSHOT` | `test_default_rejects_any_new_block`, `test_bounded_lag_rejects_an_older_quote`, `test_bounded_lag_rejects_a_reorged_quote_block` |
| Gas estimate above the signed budget (backend) | `settlement_cost_wei` | `GAS_BUDGET_EXCEEDED` | `test_estimate_above_budget_is_rejected_with_the_budget_code` |
| Wrong pool, token, router, operator or code hash on 133 (backend) | `admit_market` | `MARKET_MISMATCH`, `MARKET_UNCONFIGURED`, `DEPLOYMENT_OR_OPERATOR_MISMATCH` | `test_testnet_admission_rejects_missing_mismatch_and_wrong_deployment` |
| The Copilot cannot request execution | `route_tools`, Copilot tool list | `UNAUTHORIZED_TOOL` | `test_disallowed_batch_does_not_run_any_handler`, `test_planner_scope` |
| The Copilot refuses to send, withdraw, approve, sign or place for the user, trade on mainnet, or read another address's balance | `agent/guardrails.py`, checked before any tool or model call on both chat paths | reply with `unsupported` and the reason, no tool run | `backend/tests/test_copilot_guardrails.py` |

Commands, from the repository root after `make setup`:

```sh
forge test --root contracts --offline --no-match-contract ForkTest --match-test <name>
.runtime/venv/bin/python -m pytest backend/tests/test_preflight_lag.py backend/tests/test_live_cost_estimate.py backend/tests/test_testnet_market_admission.py backend/tests/test_agent_review.py backend/tests/test_monitor_tools.py -q
```

The Solidity tests are in `contracts/test` (`Settlement.t.sol`, `QuotedRetailSettlement.t.sol`, `InstitutionalSettlement.t.sol`, `MandateEnforcement.t.sol`). The first command mirrors the one in `scripts/integration/role_tests.py`. Run on 2026-12-03 on a copy of this worktree (Python 3.13, forge 1.5.1): the 23 Solidity tests in the table pass, and the five pytest files give 28 passed. Not run from a fresh clone.

## Quickstart

Needs Python 3.12, Node.js 22, Foundry and solc 0.8.26. Commands assume macOS, Linux or WSL.

```sh
git clone https://github.com/THISISMYCOSMOS/hsk-dual-market.git && cd hsk-dual-market
make setup                                  # venv, npm ci, frontend build
LLM_PROVIDER=ollama make dev-fork           # backend + web app on a local mainnet fork (needs the local model below)
# open http://127.0.0.1:5189/               # local trade screen
cd frontend && VITE_HSK_SETTLEMENT_CHAIN=133 npx vite --port 4318   # 133 receipts: open http://127.0.0.1:4318/#Execution%20History
.runtime/venv/bin/python -m scripts.demo.retail_testnet   # rehearsal on a local fork of 133, no broadcast; needs anvil, about 30 s
make test                                   # frontend build, browser tests, Python role tests
```

Quotes for the Copilot are read from `https://mainnet.hsk.xyz`. The testnet RPC is `https://testnet.hsk.xyz`. Never commit keys. The rehearsal uses fresh local wallets. The two testnet receipt cards read static files from `frontend/public/evidence/` and need no backend; the rest of that tab calls the backend and may show an unavailable message without it. Run on 2026-12-03 on a copy: the rehearsal, `make test-fork` (2 of the 10 fork tests in `Fork.t.sol`), `make test-authorized-fork` and `make institution-local` pass. `make setup`, `make dev-fork` and `vite` were not run from a fresh clone.

Run modes, from safest to live:

1. Local fork rehearsal: `retail_testnet.py` without flags. Broadcasts nothing.
2. Live on 133: `retail_testnet.py --live [--seller demo/trader --buyer demo/trader-2] [--out file.json]` sends real transactions from test wallets. Run it only with test wallets you control, and only with your own approval. `make institution-testnet` does the same for the institutional contract.
3. App receipts: the 133 build of the web app reads the saved evidence files. It sends nothing.

## Run the local LLM (Ollama)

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

## How it works

1. **The AI drafts, the user confirms, the contract enforces.** The Copilot has read tools (`get_pool_state`, `get_pool_activity`, `get_price_impact`, `get_pool_twap`, `get_market_price_gap`, `analyze_pool_risk`, `compare_execution_routes`, `read_order`, `read_wallet`) and one draft tool (`prepare_order`). It has no tool to register, sign, send or fill an order. "Apply to order" only edits the form. The user signs. The contract re-checks the terms on chain.
2. **A direct match must beat the DEX after costs.** The engine compares DEX-only, direct and hybrid candidates. Each side needs a positive net saving of at least 1 micro-tUSDT and at least the minimum it signed. When no candidate qualifies, nothing settles.
3. **Quotes are pinned to a block, twice.** The engine reads quotes at one block and the contract re-reads them at inclusion. The operator's gas is priced from base fee, the operator fee and the L1 data fee, and the signed budget is only a ceiling.
4. **Institutions sign a mandate.** The institution key signs an EIP-712 mandate. `InstitutionalSettlement` enforces signature, expiry, allowed counterparty, limit price, quantity match and one settlement per order. The operator key deploys, seeds test tokens and pays gas. It cannot change these terms.
5. **A rule planner backs up the small model.** The server runs the read tools from the user's stated terms when the model returns no valid tool call. The server prints the numbers from tool results. The model only picks which tool to call and which explanation to show.

## Status and limitations

What is verified (2026-12-03, branch `claude/testnet-retail-deploy`):

- Retail: two settlements on chain 133, both `DIRECT_MATCH`, status 1 (demo wallets at block 36521165, first wallets at block 36520077).
- Institutional: one deployment and one settlement on chain 133, status 1, runtime code matches the source build.
- Tests (2026-12-03, commit 1c2e823): backend pytest 310 passed, 1 failed (`test_real_stdio_mcp` timed out at its 8-second limit because importing the MCP package took 10–13 seconds on this machine; the code it checks did not change); Playwright 37 of 38 passed (one spec needs the project `.runtime` venv); Solidity 54 passed, 0 skipped (7 suites, `--no-match-contract ForkTest`, forge 1.5.1); `make test-fork`, `make test-authorized-fork` and `make institution-local` exit 0. Testnet E2E with the demo wallets is done: the trade above, the app card and the balances on 133 were checked. Frontend build count: TODO on the submission commit.
- Each testnet fix (token pair, plan validity, 133 snapshot lag, the "DEX 빼고" follow-up, wallet proof for the demo account) has a test that failed before the fix and passed after. The wallet balance display on chain 133 was checked in the browser only.

What is not true or not done:

- **Settlement on 133 is scripted.** `scripts/demo/retail_testnet.py` and `scripts/demo/institution.py` send the transactions. The web app shows the receipts. No order was settled on 133 end to end from the browser.
- **The market is tiny and test-only.** tUSDT is a test token. The pool was seeded by us with 0.04 WHSK (`seedWhskWei`), and the script comment records about 0.039 WHSK and 0.0031 tUSDT in it. Amounts show the mechanism, not the size of a saving.
- **The benchmark is our own pool.** On 133 the DEX-only benchmark is the 133 QuoterV2 quote on the pool we seeded. Quotes from mainnet 177 feed the Copilot's questions only. A mainnet deployment has not been done.
- **`realizedSavings` is `null`.** The 928 against 906 and 999 against 1,021 figures are benchmark comparisons.
- **The operator fee estimate is too low.** The service fee (36 + 35 micro-tUSDT in the demo trade) splits an estimate based on a 1 gwei base fee. The demo transaction paid about 2 gwei (operator debit 1,503,512,932,881,415 wei for 750,980 gas). At the test price of 0.08 tUSDT per WHSK that is about 120 micro-tUSDT, above the 71 collected. The first trade shows the same gap (about 118 against 70). This cost-model gap is not fixed.
- **Quote-to-settlement lag.** From the development PC the quote-to-preflight time was about 9 s (6 blocks of 2 s), so the 133 path allows a 10-block tolerance. The tolerance is opt-in in the backend (default 0), and `retail_testnet.py` turns it on by default. Chain 177 is unchanged. `settleQuoted` still reverts on `QuoteChanged` if a benchmark moved.
- **Explorer source verification is not done** (see above).
- **No refusal transaction on 133.** Refusals are shown by tests only.
- **The Copilot leans on the rule planner.** In the earlier check with the local `qwen3:1.7b`, the model chose a tool in 1 of 5 turns and the server's rule planner chose the rest. The 6-turn table in `reports/dual-market/testnet-retail-validation-20261203.md` shows 1 of 6. Drafts were correct (SELL 1,000 at 0.08) and no order was registered while drafting.
- **The institutional side is a prototype.** The order book is a simulated ledger. Counterparties B to E use server-generated test keys. The "Simulated TEE" gives no hardware isolation and no remote attestation. Orders on the institutional page are not settled on chain from the browser.
- **No mainnet deployment and no real institution integration.** See `docs/dual-market/MAINNET_READINESS.md` (overall verdict: PARTIAL).
- **Not audited.** Do not use with real funds.

## FAQ

**Where do the opposite orders come from when volume is low?**
From other users' signed orders. An order that finds no match is not lost: a signed limit order rests until its expiry, and each new order is checked against the resting ones when it arrives. A browser test on the local mock engine covers this ("a resting retail seller fills automatically when a second trader places a qualifying buy"); it has not been run on 133. If the user allowed it, the unmatched part of the incoming order can go to the DEX in the same transaction. That is tested on a fork only, and the one hybrid attempt on 133 was refused as uneconomic. What this does not solve is bootstrapping: we have no market makers or order flow lined up, and both 133 trades used wallets we control.

**Who is this for, and at what size does it help?**
WHSK/USDT traders on HashKey Chain whose orders are large enough that the DEX fee and price impact cost more than one settlement. Read-only quotes on the mainnet 177 pool (sell quotes at block 30942140, buy quotes at block 30942145, `reports/dual-market/mainnet-177-price-impact-20261203.json`) show what a full swap costs against the pool's mid price:

| Order size | DEX cost per side, incl. 0.30% fee | Buy-sell quote gap |
|---|---|---|
| 1,000 WHSK (about 80 USDT) | 0.32% | 0.64% |
| 10,000 WHSK (about 800 USDT) | 0.49% | 0.98% |
| 100,000 WHSK (about 8,000 USDT) | 2.17% sell, 2.27% buy | 4.44% |

This is an upper bound on what a full direct match could avoid, before the service fee and settlement gas, and it assumes an opposite order of the same size exists. No trade was made on 177. One settlement used 750,980 gas on 133, about nine times one swap. At the gas price in the same quote file that is about 0.03 USDT, so the quoted gap covers it at 100 WHSK (0.049 USDT) but not at 10 WHSK (0.005 USDT). This is an estimate: 133 gas units, L2 gas only, before the service fee.

**How does the service earn money?**
Today it is set to recover cost, not to earn. The engine splits the operator's estimated gas cost plus a profit target among the participants, within the fee cap each user signed; the profit target defaults to 0 (`HSK_MIN_OPERATOR_PROFIT_MICRO_USDT`). This is our server's policy; the contract only enforces each user's fee cap. The estimate is also too low (see [Status and limitations](#status-and-limitations)): the demo trade collected 71 micro-tUSDT in fees against about 120 in gas. A revenue model is not decided.

**What do I have to trust the operator with?**
Less than with a custodial venue, but not nothing.
- Funds stay in the user's wallet until settlement. The user approves the settlement contract for the order amount (in the demo, the exact WHSK amount and the tUSDT maximum plus fee caps).
- Only the operator can settle. It chooses which orders are matched, the match price and the fee, inside each user's signed limit price and fee cap and above each side's DEX benchmark plus the signed minimum improvement. Charging only cost is our server's policy; the contract does not enforce it.
- The DEX benchmark is the pool quote at inclusion. Someone who moves the pool first can make a match look better than the DEX; the signed limit price is the protection that does not depend on the pool.
- The operator decides when to run matching and could stop. Users can cancel an order or invalidate a nonce on chain themselves (`cancelOrder`, `invalidateNonce`).
- The operator sees order terms before settlement. The retail book is not private.
- On the retail contract an admin key can pause settlement; it cannot move user funds. On testnet the operator and deployer are one team key.

**How is this different from a DEX aggregator?**
An aggregator splits one order across pools. This matches two users' opposite orders with each other and uses the pool only for the incoming order's remainder, if the user allowed it. In this build the contract re-reads a DEX quote for each side at inclusion. If any quote differs from the one the plan was priced on, the transaction reverts (`QuoteChanged`); if either side does not beat its quote by its signed minimum, nothing settles (`NoTrade`). Matching opposite orders is a known idea; we do not claim it is new.

**Why an AI copilot, and why a local model?**
The copilot answers pool questions in plain language with block-pinned numbers and turns a sentence into order fields the user reviews. It has no tool that signs, sends or registers anything, and it refuses transfers, approvals, signing for the user and mainnet execution. It runs locally because institutional orders must not be sent to an external model provider. In our latest local-model test the model picked a tool itself in 1 of 6 turns; the server's rule planner handled the rest with the same tools. So the feature works without the model, and the model adds little today.

**How would an institution be onboarded and checked?**
Not built. The mandate lists the counterparties an institution allows, and the contract enforces that list, but who may be on it (KYC/AML, licensing) is outside this prototype. Counterparties B to E are test keys, settlement connects to existing infrastructure only through a mock adapter, and the TEE is simulated.

**Why "Dual-Market"? Do retail and institutional orders meet?**
No, by design. The two markets share the copilot and the fee and price-bound rules (`backend/app/economics/`); each has its own matching code (`optimizer/search.py` for retail, `institutional/routing.py` for institutional). Orders, sessions, data access and execution rights are kept separate per market. Retail orders settle through `QuotedRetailSettlement`, institutional mandates through `InstitutionalSettlement`.

## Team and license

- Team: TODO (names, roles, contact).
- Repository: https://github.com/THISISMYCOSMOS/hsk-dual-market
- License: TODO (no `LICENSE` file in the repo yet). The Solidity sources carry `SPDX-License-Identifier: MIT`.
- Event and track: TODO.
- Acknowledgements: HashKey Chain docs and explorer, HSKSwap, Ollama, Foundry.

Recorded from commit: TODO (fill after the demo is recorded).

<!-- REVIEW NOTES -->
<!--
Claim -> source file (paths relative to the repo worktree unless noted). Not checked against a clean checkout.
Items marked TODO in the body have no source.

CHANGES vs previous draft
- Hero and step GIFs replaced by PNG placeholders mapped to scenes of ../outputs/데모_시나리오_v3.md (scene times from that file). Step 3 (No Better Route) is conditional on the scenario checklist item 5.
- Lead trade is now the demo-wallet trade 0x4513...b999 (block 36521165). The first trade stays as a second row.
- "Quotes come from mainnet, settlement from testnet" was too coarse. On 133 the benchmark is the 133 QuoterV2 on our seeded pool: backend/app/execution/authorized.py prepare() (quoter = contract.functions.quoter(); whsk/usdt = contract.functions.whsk()/usdt()).
- Removed "on CPU" from the Copilot limitation. reports/dual-market/testnet-retail-validation-20261203.md says 4 CPU threads and Apple Metal were observed. No CPU-only run is recorded.
- "1 of 5 turns" kept as requested (outputs/페이블_검토_갱신_2026-12-03.md line 33). The validation report table has 6 turns, 1 with a model-chosen tool. Both are stated. Decide which to keep.

Numbers and hashes
Demo trade (tx, block, gas 750980, operatorDebitWei, estimate 868249, l2GasWei, fills 928/906 fee 36, 999/1021 fee 35, balances before/after, wallets, 4 setup txs 36521124-36521133, realizedSavings null)
  -> reports/dual-market/retail-testnet-trade-demo.json (identical to frontend/public/evidence/retail-testnet.json: python == check returned True)
First trade (0x2c78..., block 36520077, gas 733933, 928/906, 998/1021, fee 35/35, setup txs and note) -> reports/dual-market/retail-testnet-trade.json
"about 2 gwei": l2GasWei 1503461960000000 / gasUsed 750980 = 2.002e9 wei (my arithmetic). operatorDebitWei / 750980 = 2.0021e9.
"about 120 micro-tUSDT": 1503512932881415 wei x 0.08 tUSDT per WHSK = 120.28 micro-tUSDT (my arithmetic, assumes 1 HSK = 1 WHSK at the test price). First trade 117.55 (draft said 118).
"1 gwei base fee estimate", "not fixed" -> scripts/demo/retail_testnet.py comment ("~60-80 micro-tUSDT at 1 gwei"), outputs/페이블_검토_갱신_2026-12-03.md
Deployment: addresses, settlementRuntimeKeccak 0x31dd..., testPrice 0.08, seedWhskWei 4e16, 13 txs blocks 36518234-36518257 -> reports/dual-market/retail-testnet-deployment.json; shared/networks/settlement.json (133)
Pool contents "about 0.039 WHSK / 0.0031 tUSDT" -> scripts/demo/retail_testnet.py comment
Institutional: deployment/settlement tx and blocks, event, runtimeBytes 4126, runtimeMatches, transactionsSent 0, build string -> reports/dual-market/institution-testnet-evidence.json (identical to frontend/public/evidence/institution-testnet.json)
Mainnet addresses, rpc, explorer, reference block 30592078 -> config/network/mainnet.json; shared/networks/settlement.json (177). GasPriceOracle 0x4200...000F -> backend/app/execution/authorized.py (ORACLE)
RPC/explorer URLs for 133 -> docs/dual-market/NETWORK_CONFIGURATION.md
Explorer is_verified false (QuotedRetailSettlement, InstitutionalSettlement, pool; tUSDT name only) -> ../outputs/readme-research/final-gap-check.md (explorer API read, 2026-12-03). I did not re-query it.
Read-only recipe: I ran it on 2026-12-03 against https://testnet.hsk.xyz (eth_call balanceOf at 0x22d44cc / 0x22d44cd, and eth_getTransactionReceipt). Output matched blockBalancesBefore/After, status 1, block 36521165, gasUsed 750980, to = settlement contract. No transaction was sent.

Data structures
Order fields, units, validators -> backend/app/schemas/orders.py
Policy and settlement message domains, field mapping (project()), allowedExecutor = operator, recipient = maker, validAfter 0 -> backend/app/execution/authorized.py messages(); backend/app/execution/settlement.py project(), chain_message()
Policy fields (SandboxOrder + maxServiceFee, allowAutoExecution) -> backend/app/orderbook/signatures.py
On-chain Order, ORDER_TYPEHASH, domain "HSK Smart Execution" -> contracts/src/OrderValidation.sol
ExecutionPlan, Leg, settleQuoted, QuoteChanged, planId derivation, 30 s validity, max 8 legs -> contracts/src/Settlement.sol, contracts/src/QuotedRetailSettlement.sol, backend/app/execution/settlement.py build(), authorized.py prepare()
Candidate kinds and fields, reasons, eligibility -> backend/app/optimizer/search.py, backend/app/schemas/results.py, backend/app/economics/bounds.py (UserSavings.result)
Orders used in the demo (720, 1200, 200, 1) -> scripts/demo/retail_testnet.py constants. The script in the worktree differs from the one that produced the first trade (seller_name/buyer_name args); the evidence JSON does not store the orders.
Mandate fields, domain "HSK Institutional Settlement" -> contracts/src/InstitutionalSettlement.sol

Guards: test names -> contracts/test/Settlement.t.sol, InstitutionalSettlement.t.sol, MandateEnforcement.t.sol, backend/tests/test_preflight_lag.py, test_live_cost_estimate.py, test_testnet_market_admission.py, test_agent_review.py, test_monitor_tools.py. The Solidity command mirrors scripts/integration/role_tests.py. I did not run these tests for this README. No test mentions QuoteChanged (grep over contracts/test, backend/tests, scripts returned nothing).
The mapping of a failure to a test is by reading the test body (expectRevert selector), except testNoTradeAndFallbackPolicy and testRetainsPreExistingBalancesAndHonorsImprovementFloor, which I matched by name only.

Local LLM: model names and defaults -> backend/app/agent/orchestrator.py (TRADE_MODEL, CHAT_MODEL, configured(), loopback_url(), LLM_TIMEOUT, AGENT_MAX_*), backend/app/agent/order_chat.py (LLM_TIMEOUT cap 15), docs/dual-market/AI_AGENT_SPEC.md (ollama serve flags, pull, 2,048 context, 120-token draft cap, one inference), docs/dual-market/OPTIMARKET-AI-COPILOT.md (env table, 15 s pool refresh, tool list), scripts/demo/llm_check.py
Rule planner and fallback labels (selectedBy, MODEL_SELECTED_NO_TOOLS, MODEL_TOOL_SELECTION_UNAVAILABLE) -> backend/app/agent/copilot.py run_turn(); backend/app/agent/copilot_intent.py
Timings 1.3-4.9 s, 11-12 s, 4 CPU threads, Apple Metal -> reports/dual-market/testnet-retail-validation-20261203.md
"The stream then reports ..." wording and "chat asks for the exact conditions again" (observed once for one Korean phrase in the validation report) are not tested for the Ollama-down case. Unverified.
"curl /api/tags" is the standard Ollama API, not read from this repo.

UI labels, screen structure -> frontend/src/DualMarket.tsx, InstitutionalTrading.tsx, OrderChat.tsx, main.tsx, Trade.tsx, Reports.tsx (RetailTestnetSettlement). 133 build flag -> frontend/src/network.ts. Vite command and port 4318 -> .claude/launch.json (untracked, testnet-dev entry).
Unchecked wording: step 1 "read-only/mainnet label" and step 3 "No Better Route" are plans, not verified UI behavior.
Makefile targets -> Makefile. Local URL http://127.0.0.1:5189/ -> README.md (section 7). retail_testnet module path scripts.demo.retail_testnet unverified. check_retail_testnet.py invocation unverified (reads scripts/integration/check_retail_testnet.py only).
Tests line -> given by the user (2026-12-03). Not re-run by me.
Solidity SPDX MIT -> contracts/src/*.sol headers. No LICENSE file (final-gap-check.md).
Pitch/exemplar rubric -> ../outputs/readme-research/exemplar-readmes.md, similar-repos.md. Gap fixes -> final-gap-check.md gaps 1, 3, 5.

Open TODOs: hosted video URL (the MP4 is in the repo), deck URL, team, license, event/track, who deployed 133 router/quoter, retail bytecode comparison or explorer verification, QuoteChanged negative test, frontend build count on the submission commit, fresh-clone quickstart check, CPU-only timing, commit hash for the PNGs.
Images: docs/media/*.png are stills of reports/optimarket-demo-133/OptiMarket-Demo-133.mp4 (08 is the frame at 1:48, subtitle bar cropped). Each was opened and its values checked against the evidence JSON.
README TODO check (commands run on a copy of the worktree): ../outputs/readme-todo-check.md.
-->
