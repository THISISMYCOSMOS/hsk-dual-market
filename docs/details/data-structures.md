# Data structures

Back to the [README](../../README.md).

## 1. The signed order (backend `Order`)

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

## 2. The two EIP-712 messages per order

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

## 3. The execution plan sent to the contract

`ExecutionPlan` in `contracts/src/Settlement.sol`, built by `build()` in `backend/app/execution/settlement.py`.

| Field | Meaning |
|---|---|
| `planId` | `keccak(contract address, quote block hash, encoded plan)`. Stored in `executedPlan`, so a plan runs once. |
| `executionDeadline` | Unix seconds: the smallest of the authorization expiry, now + 30 s and every order deadline |
| `legs[]` (1 to 8) | Each leg: `signedOrder`, `directWHSK`, `directUSDT`, `feeUSDT`. Leg 0 is the primary order. |
| `dexWHSK`, `dexCashLimit` | WHSK sent to the DEX for the remainder and the bound on its cash side. Both zero or both set. |
| `tryFallback` | Reserved. Always `false`. Never authorizes another trade. |

`settleQuoted(plan, benchmarks[])` adds one DEX benchmark per leg (micro-USDT). The contract recomputes each quote and reverts with `QuoteChanged` on any difference.

## 4. Route candidates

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

## 5. Evidence JSON files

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
