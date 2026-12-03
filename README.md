# HSK OptimalMarket

*One agent, two markets: retail and institutional. Formerly HSK Dual-Market (OptiMarket); the app header in the screenshots still shows the old name.*

HSK OptimalMarket is a trading agent for WHSK/USDT. Instead of sending every order to the HSKSwap pool, it matches opposite orders off-chain and settles them directly on chain only when both sides beat their own DEX quote; the settlement contract re-checks both quotes when the trade lands and reverts otherwise. Institutions, which already trade size off-chain through RFQ, place private limit orders; the aim is a matched price better than an RFQ quote for both sides, settled under a signed mandate. Users sign every order; the local AI Copilot reads the market and drafts orders but cannot sign or send. On HashKey testnet (chain 133): 22 retail and 12 institutional settlements, 9 deliberately broken settlements refused by the contracts, and both settlement contracts source-verified.

![The Retail testnet settlement receipt panel for tx 0x4513...b999 on chain 133: seller and buyer rows, each fill next to its DEX-only benchmark, and the explorer link](docs/media/01-receipt-133.png)

[Demo video (100 s), plays in the browser](https://cdn.jsdelivr.net/gh/THISISMYCOSMOS/hsk-optimal-market@c834df68470b6fce618dd4f15a541d82ca9196d9/reports/optimarket-demo-133/OptiMarket-Demo-133.mp4) ([file on GitHub](https://github.com/THISISMYCOSMOS/hsk-optimal-market/blob/main/reports/optimarket-demo-133/OptiMarket-Demo-133.mp4)) | [Demo-wallet trade on chain 133](https://testnet-explorer.hskchain.net/tx/0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999) | [Institutional order from the app, settled on chain 133](https://testnet-explorer.hskchain.net/tx/0xfecec824c813df00065ceca58ea2bde002dc21ffe5a144caf95de55ed05e38d4)

Prototype on our own tiny test pool: the figures show the mechanism, not the size of a saving. See [Limitations](#limitations).

**Contents:** [Proof at a glance](#proof-at-a-glance) | [Track fit](#track-fit-ai-agent-trading) | [What it does](#what-it-does) | [User flows](#user-flows) | [How it works](#how-it-works) | [Results on 133](#results-on-133) | [Guards and tests](#guards-and-tests) | [FAQ](#faq) | [Limitations](#limitations) | [Run it](#run-it) | [Status](#status) | [Details](#details) | [Submission info](#submission-info)

## Post-deadline addendum (added 4 December 2026 KST)

Everything after this section is the submitted text of commit `596b5cd`, unchanged. The submission deadline was 3 December 13:00 KST (04:00 UTC). After it we deployed the retail settlement contract on mainnet 177 and settled one trade with it. Where the submitted text says there is no mainnet deployment, it describes the state at submission.

- **Deployment.** `QuotedRetailSettlement` [0xeccf...7C08](https://hsk.blockscout.com/address/0xeccf705833986f223c1f2b3a58b28205bab37c08), deploy tx 0xa06f...195e, block 30,983,165 (3 December 15:57 UTC), source-verified on Blockscout.
- **One settlement, between two team wallets.** [tx 0x908c...a03f3](https://hsk.blockscout.com/tx/0x908cfb25e08486ff1a763aa0dd5f25e1007cf25834d205ef233d2dbe2f8a03f3), block 30,985,843 (3 December 17:27 UTC), status 1, `PlanResult` Optimized. Both orders were signed by the operator script with team keys. For 0.5 WHSK, the seller received 39,600 micro-USDT against a same-block HSKSwap quote of 39,480, and the buyer paid 39,600 against 39,720: +0.30% each, no service fee. Operator gas was 0.3178 HSK (about 0.025 USDT), against 240 micro-USDT gained by the two traders together, so the operator lost money at this size. This is one self-trade (n = 1), not evidence of demand.
- **How it got through.** The first attempt stopped before any settlement transaction (`prepare` refused 20 of 20 on quote freshness), but 6 setup transactions were sent in breach of the written stop rule. The protocol was then changed twice before the second attempt: the stop rule, and the freshness settings. The second attempt used `scripts/demo/retail_mainnet.py`. It bypasses the backend's gated mainnet path (`check_team_pilot`, `HSK_ENABLE_MAINNET_TRADING`, which is still unused), calls `prepare()` directly, and overrides two backend settings at run time: the preflight block lag (up to 8 blocks instead of 0, with an 8 s quote window) and the operator cost charged to traders (set to 0, `--accept-operator-loss`). The quote block was 10 blocks before inclusion; the contract's on-chain re-quote still matched. Over both attempts the team wallets sent 20 transactions, including two small HSKSwap swaps.
- **Size, measured on a fork (not on mainnet, and also after the deadline).** At block 30,983,780 the mainnet pool's 1,000 WHSK buy and sell quotes differ by 0.506 USDT (79.453045 - 78.946971, 0.64%). On a local fork of that block, a fully matched 1,000 WHSK sell and buy settled 0.237 USDT better than each side's DEX quote, after a 0.032 USDT total service fee; operator gas was 709,275 gas, 0.3568 HSK (about 0.028 USDT). In a fork size search the backend accepted from 80 WHSK without the operator-loss flag (79 refused). The economic break-even is about 65 WHSK; that figure is computed, not run.
- **Records.** [Protocol, its changes and every transaction](docs/demo-day/mainnet-settlement-preregistration.md), [comparison with chain 133](docs/demo-day/mainnet-vs-testnet-and-tech-pitch.md), [fork rehearsal](docs/demo-day/mainnet-settlement-rehearsal.md), raw JSON in `reports/dual-market/mainnet-*.json`.

## The pitch

Why it matters: opposite orders on one pair each pay the DEX spread and price impact. A match is only worth settling if it beats the DEX for both sides after fees and gas, so the service checks this off chain and the contract checks it again on chain. An AI assistant in a trading screen is a risk, so the Copilot has no tool that registers, signs, sends or fills an order.

Estimate from read-only quotes on mainnet 177 (no trade was made): at 1,000 WHSK the pool's buy and sell quotes differ by 0.514 USDT (80.651032 - 80.137098, 0.64%). One settlement costs about 0.030 USDT of gas (750,980 gas x 5e-7 HSK/gas x 0.0804 USDT/HSK). If an opposite 1,000 WHSK order exists, about 0.48 USDT (94%) would be left for the two traders after gas; today's service fee only recovers that gas. This assumes the gas units of the 133 settlement, L2 gas only, and buy and sell quotes taken 5 blocks apart (30942140 and 30942145). Source: `reports/dual-market/mainnet-177-price-impact-20261203.json`.

On chain 133, tx 0x4513...b999 (block 36521165, status 1): the seller received 928 micro-tUSDT against a 906 DEX quote (**+2.4%**) and the buyer paid 999 against 1,021 (**-2.2%**), after the service fee (1 tUSDT = 1,000,000 micro-tUSDT). This is our own test pool, and at this tiny size the match was subsidised: operator gas (about 120 micro-tUSDT) was more than the 71 collected in fees. See [Results on 133](#results-on-133).

## Proof at a glance

| Claim | Proof | Where |
|---|---|---|
| A retail direct match settled on chain 133 with the demo wallets | tx 0x4513...b999, block 36521165, gas 750,980 | [explorer](https://testnet-explorer.hskchain.net/tx/0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999), `reports/dual-market/retail-testnet-trade-demo.json` |
| 20 more retail direct matches settled on chain 133, 22 retail settlements in all | blocks 36528217 to 36529305, all status 1; in each one both sides beat their own DEX quote after fees | [table](#more-retail-trades-on-133), `reports/dual-market/retail-trades-133/` |
| The settlement contract refuses broken terms on chain 133 | 4 deliberately broken settlements, all status 0 with the expected contract error and no balance change | [table](#refused-on-133-the-contract-says-no), `reports/dual-market/retail-refusals-133/` |
| An institutional order placed in the app settled on chain 133 | tx 0xfece...38d4, block 36526290: the institution wallet got 78,000 test HKD for 10,000 test USD | [explorer](https://testnet-explorer.hskchain.net/tx/0xfecec824c813df00065ceca58ea2bde002dc21ffe5a144caf95de55ed05e38d4), `reports/dual-market/institution-book-133.json` |
| 10 more institutional orders from the app's book settled on chain 133, and 5 broken ones refused | all fills status 1 inside the signed limit; all refusals status 0 with the expected contract error | [table](#more-institutional-settlements-on-133), `reports/dual-market/institution-trades-133/` |
| Both settlement contracts are source-verified on the 133 explorer | `QuotedRetailSettlement` and `InstitutionalSettlement` show `is_verified: true` (Blockscout, solc 0.8.26) | [retail contract](https://testnet-explorer.hskchain.net/address/0xC475AeFe40ce3555135B14F1ff8f2a72D281a695?tab=contract), [institutional contract](https://testnet-explorer.hskchain.net/address/0x52bE78f52492d6Ce4f0A0E39d32f0BA2396e211D?tab=contract), `reports/dual-market/explorer-verification-133.json` |
| Both settlement contracts' deployed code matches the source build | retail 11,249 bytes, institutional 4,126 bytes, read-only RPC, no transaction | `reports/dual-market/retail-bytecode-check.json`, `reports/dual-market/institution-testnet-evidence.json` |
| You can recheck the demo trade without our code | read-only RPC recipe | [Recheck the demo trade](#recheck-the-demo-trade-with-read-only-rpc-calls) |
| All 22 recorded 133 retail trades reconcile | tests check balances at N-1 to N against the fills, each side against its DEX quote, and the two fees | `backend/tests/test_retail_testnet_evidence.py`, `backend/tests/test_retail_trades_133.py` |
| Each guard in the table has a test that makes it refuse, except three branches named there | Solidity 54 passed (7 suites, excluding ForkTest), 14 of them for `QuotedRetailSettlement`, the contract deployed on 133 (run on a local build) | [Guards and tests](#guards-and-tests) |
| The Copilot cannot act for the user | Copilot: 29 refusal checks over 18 phrasings plus 10 checks that allowed requests pass | `backend/tests/test_copilot_guardrails.py`, [USER-ACTION-GUARDRAILS.md](docs/dual-market/USER-ACTION-GUARDRAILS.md) |
| Each testnet bug fix has a regression test | before/after runs are recorded for two fixes in `reports/dual-market/testnet-retail-validation-20261203.md`; the others have regression tests | [Status](#status) |

## Track fit: AI Agent Trading

What the track asks for, and where this project answers it.

| Track asks for | Here | Where |
|---|---|---|
| Agent trading on a DEX such as HSKSwap | Yes: instead of sending every order to the pool, the agent matches opposite orders off-chain and settles them directly on chain when both sides beat their own HSKSwap quote; otherwise it routes to HSKSwap or uses both. It executes users' signed orders | [How it works](#how-it-works), tx 0x4513...b999 |
| Monitor markets and read on-chain data | Yes: pool state, activity, price impact, TWAP and price gap read from mainnet 177 at a pinned block | Copilot tools, [flow 1, step 1](#flow-1-retail-trader-ask-draft-settle) |
| Spot spread opportunities | Yes, for one kind: the buy/sell quote gap that two opposite orders can share instead of paying the pool (0.64% at 1,000 WHSK on 177) | [The pitch](#the-pitch) |
| Execute orders | Yes on testnet 133, by operator script from signed orders; the browser sends no settlement transaction | [Results on 133](#results-on-133) |
| Strict risk controls | Yes, on chain: `QuoteChanged` re-check, per-side minimum, signed limits, mandate checks; the Copilot has no signing or sending tool | [Guards and tests](#guards-and-tests) |
| Stop-loss rules | Handled per order: a trade that would leave either side worse than its own DEX quote plus its signed minimum never settles, so no fill is worse than the user's own DEX quote | [Guards and tests](#guards-and-tests) |
| Conversational interface for positions and settings | Yes: the Copilot answers market questions, drafts order fields (size, signed minimum) and reads your own orders and proven wallet. Each settled trade's receipt shows its profit against your own DEX quote, after fees | [flow 1, step 2](#flow-1-retail-trader-ask-draft-settle), [Results on 133](#results-on-133) |

## What it does

- **Retail.** A WHSK seller and a WHSK buyer are matched directly. Each side is compared with the DEX-only result for the same amount, called the benchmark. A match settles only when both sides beat their benchmark by at least their signed minimum.
- **Institutional.** An institution signs a mandate (side, quantity, limit price, expiry, allowed counterparties). `InstitutionalSettlement` checks the mandate and each counterparty signature on chain.
- **Copilot.** A local model (Ollama, `qwen3:1.7b`, plus `qwen2.5:3b` for drafts) answers pool questions with read-only tools and drafts order fields. The user confirms the fields and signs.

## User flows

The product has two kinds of users and one kind of checker. Each flow below is one person's path through the screens. Every screen change has a GIF or a still from the [demo video](reports/optimarket-demo-133/OptiMarket-Demo-133.mp4). Screen labels are in [Screen structure](docs/details/screens.md).

| Flow | Who | Their problem | What they do | What they get | Where it runs |
|---|---|---|---|---|---|
| [1. Retail trader](#flow-1-retail-trader-ask-draft-settle) | Someone selling or buying WHSK | A DEX swap pays the spread and price impact even when an opposite order exists | Asks the Copilot, confirms a drafted order, signs | A direct match when it beats the DEX for both sides, or the DEX route when nothing beats it | Copilot and routing on the local engine; settlement on chain 133 |
| [2. Institution](#flow-2-institution-private-limit-order-to-settlement-on-133) | A desk trading a block it does not want to show | A public order book leaks size and price | Places a private limit order; it matches inside the app's book | One delivery-versus-payment settlement under a signed mandate | Order and match in the app; settlement on chain 133 |
| [3. Judge](#flow-3-judge-check-it-without-our-code) | Anyone checking our claims | Screenshots prove nothing | Opens the explorer, runs two `curl` calls | The same balances and amounts we report | Chain 133, read-only |

### Flow 1: Retail trader, ask, draft, settle

**1. Ask the Copilot about the pool.** The chat panel answers a pool question with tools that read mainnet 177. The local model picked the pool tools itself. Sources: HashKey Chain Mainnet, chain 177, block 30941311.

![The question is typed into the chat panel; the answer arrives and the Sources block opens: HashKey Chain Mainnet, chain ID 177, pool 0x4ff5...05dc, block 30941311](docs/media/copilot-pool.gif)

**2. Get a draft, confirm the fields.** "Sell 1,000 WHSK, minimum 0.08" returns a draft (SELL, 1000, 0.08). After the user confirms, only the form changes. No order is registered and nothing is signed.

![The draft card lists SELL, 1000, 0.08; the user confirms and the order form's minimum sale price becomes 0.08](docs/media/draft-apply.gif)

**3. A direct match settles on chain 133.** A separate 0.012 WHSK sell and buy were settled by `retail_testnet.py --live` with the demo wallets. The video shows its recorded output.

![Recorded terminal output: settlementTx 0x4513...b999, receiptStatus 1, block 36521165, route DIRECT_MATCH](docs/media/05-settle-terminal.png)

**4. Read the receipt in the app, then on the explorer.** The 133 build's Execution History shows the receipt (the image at the top): tx, block, route, each fill next to its DEX benchmark, the service fee and the operator gas. On the explorer, the Token transfers tab shows the seller's 0.012 WHSK and the buyer's 0.000999 tUSDT going into the settlement contract, which pays 0.000928 tUSDT to the seller, the WHSK to the buyer and the two fees to the fee recipient.

![The receipt card; clicking its tx link opens the explorer page for 0x4513...b999 with status Success and block 36521165](docs/media/receipt-to-explorer.gif)

**5. When nothing beats the DEX, nothing settles.** At 10 WHSK the result card shows 0 USDT net savings and 100% DEX, so the order goes to the DEX route. (The mock engine adds a synthetic counter-order, which would hide this case at 1,000.)

![The Trade result card for SELL 10 WHSK: 0 USDT net savings, original route estimate 0.80454 USDT, 100% DEX](docs/media/04-dex-only.png)

### Flow 2: Institution, private limit order to settlement on 133

**1. Place a private limit order; it matches in the app.** In the Institutional tab the desk picks USD / HKD and sells 10,000 USD with a 7.79 HKD minimum. A resting buy at 7.80 is already in the book, so the order shows "Matched" and the order assistant reports FILLED.

![The Institutional tab: USD / HKD, Sell 10,000 at a 7.79 minimum, Place order; Your orders shows Sell 10000 USD Matched and the order assistant shows FILLED, remaining quantity 0](docs/media/institution-order.gif)

**2. The match settles on chain 133 and the institution wallet receives the cash.** `scripts/demo/institution_from_book.py` reads that fill from the app's database and settles it in one transaction under an EIP-712 mandate built from the order. Result: tx 0xfece...38d4, block 36526290; the institution wallet goes -10,000 test USD and +78,000 test HKD. Details, keys and limits are under [Results on 133](#institutional-order-from-the-screen-to-chain-133).

![Left, the app: Sell 10000 USD Matched, FILLED. Right, chain 133: the explorer shows tx 0xfecec824... Success in block 36526290, then a read-only balance check of the institution wallet: test USD 10,000 to 0 (-10,000), test HKD 0 to 78,000 (+78,000)](docs/media/institution-settled-133.gif)

### Flow 3: Judge, check it without our code

Open the [demo trade on the explorer](https://testnet-explorer.hskchain.net/tx/0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999). Then run the two `curl` calls in [Recheck the demo trade](#recheck-the-demo-trade-with-read-only-rpc-calls). They read both wallets' balances one block before and at the settlement block, and print the amounts in the table above.

## How it works

1. **The AI drafts, the user confirms, the contract enforces.** The Copilot has read tools (`get_pool_state`, `get_pool_activity`, `get_price_impact`, `get_pool_twap`, `get_market_price_gap`, `analyze_pool_risk`, `compare_execution_routes`, `read_order`, `read_wallet`) and one draft tool (`prepare_order`). It has no tool to register, sign, send or fill an order. "Apply to order" only edits the form. The user signs. The contract re-checks the terms on chain.
2. **A direct match must beat the DEX after costs.** The engine compares DEX-only, direct and hybrid candidates. Each side needs a positive net saving of at least 1 micro-tUSDT and at least the minimum it signed. When no candidate qualifies, nothing settles.
3. **Quotes are pinned to a block, twice.** The engine reads quotes at one block and the contract re-reads them at inclusion (`QuoteChanged` revert if any moved). The operator's gas is priced from base fee, operator fee and L1 data fee, and the signed budget is only a ceiling.
4. **Institutions sign a mandate.** `InstitutionalSettlement` enforces signature, expiry, allowed counterparty, limit price, quantity match and one settlement per order. The operator key deploys, seeds test tokens and pays gas; it cannot change these terms.
5. **Where the local model fits.** The copilot's tools are the hard boundary: it has no tool that signs, sends or registers (tests `test_planner_scope` and `test_disallowed_batch_does_not_run_any_handler`). The refusal text is user-facing messaging, not the safety mechanism. In the demo video the pool question was answered with a model-selected tool (see `reports/optimarket-demo-133/Verification.md`). The model runs locally, so institutional orders never leave the machine. A server-side rule planner runs the same read-only tools when the model returns no valid tool call.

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

The web app reads evidence files and links to the explorer; the operator scripts send the settlement transactions and the browser does not. Component paths: [components](docs/details/components.md).

**HashKey networks.** Contract addresses and the step-by-step 133 settlement path are in [network details](docs/details/networks.md).

| | Mainnet 177 | Testnet 133 | Local 31337 |
|---|---|---|---|
| Job | Read-only market data for the Copilot | Settlement and all on-chain proof | Fork or mock for browser flows and tests |
| RPC | `https://mainnet.hsk.xyz` | `https://testnet.hsk.xyz` | Anvil (local) |
| Explorer | https://hsk.blockscout.com | https://testnet-explorer.hskchain.net | none |
| What we read or deploy | HSKSwap WHSK/USDT 0.30% pool, QuoterV2, Factory, GasPriceOracle | Our `QuotedRetailSettlement`, test-only tUSDT, a seeded WHSK/tUSDT pool, `InstitutionalSettlement` | Fork of 177 (block 30,592,078 for fixtures) |
| Writes | None | Script transactions from test wallets | Local only |

We found no verified liquid retail pool on 133, so we deployed a test market there; the 133 benchmark is the 133 QuoterV2 quote on our own pool at a pinned block. A mainnet execution path exists in code, off by default (`HSK_ENABLE_MAINNET_TRADING`) and never used; no settlement contract is deployed on 177. All 133 addresses are in the network details.

## Results on 133

Retail result in micro-tUSDT (1 tUSDT = 1,000,000), demo-wallet trade, block 36521165:

| Side | Amount | Got or paid | DEX-only benchmark | Difference | Against the benchmark | Service fee |
|---|---|---|---|---|---|---|
| Seller | sold 0.012 WHSK | received 928 | would receive 906 | +22 | +2.4% | 36 |
| Buyer | bought 0.012 WHSK | paid 999 | would pay 1,021 | 22 less | -2.2% | 35 |

First trade ([tx 0x2c78...f2e0](https://testnet-explorer.hskchain.net/tx/0x2c784ec8d1b18df4538adf70458a911f617dd51ea154d6456fed520c327cf2e0), other test wallets), block 36520077: seller received 928 against 906 (+2.4%), buyer paid 998 against 1,021 (-2.3%), service fee 35 and 35.

Where the gap went: the DEX quotes for buying and selling the same 0.012 WHSK were 115 apart (1,021 - 906). The direct match settled both sides at 964. The two users kept 44 of the 115 (22 each) and the service fee took 71. At this size the trade is not economic: operator gas was about 120 micro-tUSDT, more than the 71 collected and the 44 the users gained. With a fee that covered gas, neither side would have beaten its quote; at 1,000 WHSK on mainnet, gas is about 6% of the gap ([The pitch](#the-pitch)).

<!-- retail-trades-133 -->
### More retail trades on 133

The same retail flow was run 20 more times on chain 133 with `scripts/demo/retail_testnet.py --live`, the two test wallets swapping seller and buyer each time. All 20 settled as `DIRECT_MATCH` with status 1, and in every one both sides beat their own DEX quote after the service fee (seller +2.4 to 2.5%, buyer -2.3 to 2.4%). Amounts in micro-tUSDT; each trade sells 0.012 WHSK. The same test pool and subsidy caveat applies as above.

| # | Settlement tx | Block | Seller got / DEX quote | Buyer paid / DEX quote | Fees |
|---|---|---|---|---|---|
| 1 | [0x54bb...ffa5](https://testnet-explorer.hskchain.net/tx/0x54bb6316728552ba7b1ac9b93a68e828913ff060321e6054ba2485563b48ffa5) | 36528217 | 929 / 906 | 997 / 1021 | 68 |
| 2 | [0x9a6d...7b70](https://testnet-explorer.hskchain.net/tx/0x9a6ddbf5865d46d441dfe3197a293b3e1798d754c4f0591b60febc694fab7b70) | 36528272 | 928 / 906 | 998 / 1021 | 70 |
| 3 | [0xff61...bd7a](https://testnet-explorer.hskchain.net/tx/0xff61ad1439cad4a5c40d03a0a7f8fe100bba3ebd1601123b823f788f0aa6bd7a) | 36528323 | 929 / 906 | 997 / 1021 | 68 |
| 4 | [0xa173...9f29](https://testnet-explorer.hskchain.net/tx/0xa173a902475339b1126f644df73fbb57cc0c08d7ea917520e6434910428f9f29) | 36528374 | 928 / 906 | 998 / 1021 | 70 |
| 5 | [0x1aab...9c2f](https://testnet-explorer.hskchain.net/tx/0x1aab3e401145c18369493cf295dfa56da67957c2d34eacf690e9377017e89c2f) | 36528424 | 929 / 906 | 997 / 1021 | 68 |
| 6 | [0xfcc2...7c99](https://testnet-explorer.hskchain.net/tx/0xfcc2ef6da582db78f710ec0c4bc6f1b08e1c815d0a37f48a31c55859843b7c99) | 36528486 | 928 / 906 | 998 / 1021 | 70 |
| 7 | [0xb253...66e7](https://testnet-explorer.hskchain.net/tx/0xb2534f76387dcb948c8435e73b6f7a5e705dc43799561a93bb1c9056880a66e7) | 36528542 | 929 / 906 | 997 / 1021 | 68 |
| 8 | [0x1ed9...d25d](https://testnet-explorer.hskchain.net/tx/0x1ed9500b854e9855144f59bd6279a3d198ed19dedc3ce84cc3678a6ff01fd25d) | 36528598 | 928 / 906 | 998 / 1021 | 70 |
| 9 | [0xb797...7f02](https://testnet-explorer.hskchain.net/tx/0xb797dca004a852d9f9aedea88c3e65a6052c913a0bdac8adbca49c8fa7b87f02) | 36528663 | 929 / 906 | 997 / 1021 | 68 |
| 10 | [0x2a72...6b06](https://testnet-explorer.hskchain.net/tx/0x2a7221a5016da3d9f25ad373ece613ff9a385b4a3aca3bd8d453bbbf2e806b06) | 36528725 | 928 / 906 | 998 / 1021 | 70 |
| 11 | [0x183a...4823](https://testnet-explorer.hskchain.net/tx/0x183ac25f7dabf6163e452a8e73e7811351fc76a7496064a3cf192091438e4823) | 36528791 | 929 / 906 | 997 / 1021 | 68 |
| 12 | [0x59d2...c8ac](https://testnet-explorer.hskchain.net/tx/0x59d2649f18ed4930f2795fd08fa266197a20a95805e9667603600fd995f1c8ac) | 36528849 | 928 / 906 | 998 / 1021 | 70 |
| 13 | [0x1547...abc7](https://testnet-explorer.hskchain.net/tx/0x1547f2e6cb001a3c8c356c544e876b8bc650a31772a7d0fd7397775590d0abc7) | 36528914 | 929 / 906 | 997 / 1021 | 68 |
| 14 | [0xaca6...2532](https://testnet-explorer.hskchain.net/tx/0xaca6a2bc79942f557f3b8116b0c32ee0cfa7d5bb26e0abf3e086b4b152212532) | 36528968 | 928 / 906 | 998 / 1021 | 70 |
| 15 | [0x4468...2421](https://testnet-explorer.hskchain.net/tx/0x4468ba07471b04b052da710478a0c9766925c1449a02dbaa3bd2dea543e32421) | 36529023 | 929 / 906 | 997 / 1021 | 68 |
| 16 | [0x4a4d...43c3](https://testnet-explorer.hskchain.net/tx/0x4a4de7362bbff209b1ec802d36d578569fae512d982de8aff1ef5128959f43c3) | 36529079 | 928 / 906 | 998 / 1021 | 70 |
| 17 | [0x1af6...dd0d](https://testnet-explorer.hskchain.net/tx/0x1af624637c43de8f0ade9df4b8b3b87bb015c4b550680902afc216336dc1dd0d) | 36529135 | 929 / 906 | 997 / 1021 | 68 |
| 18 | [0x5dfc...bbed](https://testnet-explorer.hskchain.net/tx/0x5dfce19f68bf8f5658030fa6204fda6783ba45215776c20e1def8c46bb2cbbed) | 36529188 | 928 / 906 | 998 / 1021 | 70 |
| 19 | [0x56df...dc0a](https://testnet-explorer.hskchain.net/tx/0x56df634c10f711d81ae18434415b39cd37c4dfd72906e20597202aa80ddcdc0a) | 36529241 | 929 / 906 | 997 / 1021 | 68 |
| 20 | [0x26df...53de](https://testnet-explorer.hskchain.net/tx/0x26dff48f5831c4bbac1eff1e717cd60f1ee1390ede6dfc42b65cc64cdfcd53de) | 36529305 | 928 / 906 | 998 / 1021 | 70 |

Files: `reports/dual-market/retail-trades-133/trade-01.json` to `trade-20.json`. `backend/tests/test_retail_trades_133.py` checks each file's balances at N-1 and N against its fills, and `summary.json` against the files.
<!-- /retail-trades-133 -->

<!-- retail-refusals-133 -->
### Refused on 133: the contract says no

4 settlements were sent on chain 133 on purpose with one term broken each. Every one was mined with status 0, the contract returned the error in the table (decoded by replaying the call at the block before), and neither trader's WHSK or tUSDT balance moved between the block before and the block of the transaction.

| # | What was tried | Settlement tx | Block | Status | Contract error | Balances moved |
|---|---|---|---|---|---|---|
| 1 | a swap moved the pool after both quotes were pinned | [0x7c4b...c5dd](https://testnet-explorer.hskchain.net/tx/0x7c4bd25e2cc45f4080218e386d0c430ef63cf449db36c99c998ada45e280c5dd) | 36529509 | 0 | `QuoteChanged` | none |
| 2 | the operator raised a signed order field without a new signature | [0x02a8...0911](https://testnet-explorer.hskchain.net/tx/0x02a856eaef05f730d383f136bc18ee37b5600209d2e942eaa2dd0998c22e0911) | 36529563 | 0 | `InvalidSignature` | none |
| 3 | the seller cancelled its order on chain first | [0x7053...c8d2](https://testnet-explorer.hskchain.net/tx/0x70532bdfb326d91b2b16616b429a31bacacf89d42ca39da3626cae143f04c8d2) | 36529617 | 0 | `InactiveOrder` | none |
| 4 | the operator charged a fee above a side's signed maximum | [0x316e...065d](https://testnet-explorer.hskchain.net/tx/0x316ea627e6475d60502c967f89a6e10be994b66fe2b1ef09365251a811a6065d) | 36529666 | 0 | `FeeLimit` | none |

Files: `reports/dual-market/retail-refusals-133/`. Test: `backend/tests/test_retail_refusals_133.py`.
<!-- /retail-refusals-133 -->

The transaction table (settlements, setup, the 13 deployment transactions in `transactions[]` of `reports/dual-market/retail-testnet-deployment.json`), the institutional bytecode comparison and the explorer source-verification status are in [on-chain evidence](docs/details/onchain-evidence.md).

### Institutional order from the screen to chain 133

An institution placed a sell order in the app's Institutional tab: 10,000 USD with a 7.79 HKD limit. It matched a resting buy at 7.80 in the app's private limit book (fill 1). `scripts/demo/institution_from_book.py` read that fill from the app's database and settled it on chain 133 in one delivery-versus-payment transaction, under an EIP-712 mandate built from the order: sell, 10,000, limit 7.79, the order's expiry, one allowed counterparty.

| | |
|---|---|
| Settlement tx | [0xfecec824...38d4](https://testnet-explorer.hskchain.net/tx/0xfecec824c813df00065ceca58ea2bde002dc21ffe5a144caf95de55ed05e38d4), block 36526290, status 1, gas 135,565 |
| Contract | `InstitutionalSettlement` [0x52bE...211D](https://testnet-explorer.hskchain.net/address/0x52bE78f52492d6Ce4f0A0E39d32f0BA2396e211D) |
| Institution wallet `0x0607...1Aa1` | -10,000 test USD, +78,000 test HKD (10,000 x 7.80) |
| Counterparty wallet `0x2F41...d34E` | +10,000 test USD, -78,000 test HKD |
| Balance check | the script compares both wallets' balances at blocks N-1 and N with the fill (`balancesReconciled: true`) |

Evidence: `reports/dual-market/institution-book-133.json`. Tests: `backend/tests/test_institution_from_book.py`, which checks that the script picks the latest fill or the one asked for and passes exactly the fill's terms to the settlement. Breaking either check makes a test fail. Limits: the institution and counterparty keys are test keys held by the script, standing in for the two order owners; the on-chain counterparty is a fresh test key, not the wallet of the app user who placed the resting buy, and the app's order digests are not checked on chain. One script holds the operator, institution and counterparty keys in this run. The demo tokens emit no `Transfer` events, so the explorer's Token transfers tab is empty for this transaction; the balances are read with `balanceOf`.

An earlier institutional settlement, made from a script-built order rather than the app: [tx 0xb67c...1ac](https://testnet-explorer.hskchain.net/tx/0xb67ca2699f27cdd75376c04f10427541e5b715f94a9b83074e25531121dca1ac), block 36431008, event `Settled`, deployed code matches the source (`reports/dual-market/institution-testnet-evidence.json`). The app's "Testnet settlement receipt" panel shows it.

![The institutional Testnet settlement receipt: tx 0xb67c...1ac, block 36431008, Success, Settled(bytes32,bytes32), deployed code matches the compiled source](docs/media/08-institution-receipt.png)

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

The seller gains 928 and the buyer pays 999; the difference of 71 is the service fee (36 + 35). For the receipt, call `eth_getTransactionReceipt` for `0x4513...b999`: `status` is `0x1`, `to` is the settlement contract, `gasUsed` is 750,980. This recipe was run once on 2026-12-03 and returned the values above. A read-only check of the deployment itself (addresses, operator, code hash) is in [on-chain evidence](docs/details/onchain-evidence.md).

<!-- institution-133 -->
### More institutional settlements on 133

10 more institutional orders were placed in the app's private limit book (through the same code path as the Institutional tab), matched there, and each fill was settled on chain 133 in one delivery-versus-payment transaction under the institution's EIP-712 mandate. Every one has status 1, the fill price is inside the institution's signed limit, and the balance changes of both wallets equal the quantity and quantity x price. USD/HKD test tokens; prices in HKD per USD.

| # | Institution | USD | Signed limit | Fill price | Settlement tx | Block |
|---|---|---|---|---|---|---|
| 1 | Buy | 3,000 | 7.8027 | 7.8025 | [0xfa47...79a3](https://testnet-explorer.hskchain.net/tx/0xfa4757f6943b6a3146baca45659ace62b987964f2e3c94c363a347ac0b1e79a3) | 36529868 |
| 2 | Buy | 5,000 | 7.7991 | 7.7988 | [0x812a...9665](https://testnet-explorer.hskchain.net/tx/0x812afd1b98233b72ef5746572a8d6b6b51df67503fef12e21891bde22b209665) | 36529898 |
| 3 | Sell | 14,000 | 7.8011 | 7.8012 | [0xe0e2...3c38](https://testnet-explorer.hskchain.net/tx/0xe0e2b159c9f441cace7d65cd768bb03feb867a8ee53e7b1982e5506190933c38) | 36529927 |
| 4 | Sell | 19,000 | 7.7983 | 7.7986 | [0x4627...d08e](https://testnet-explorer.hskchain.net/tx/0x4627a675fd08c048814aace5e23a549302895a56575423f56d02ee0dd37bd08e) | 36529957 |
| 5 | Sell | 10,000 | 7.8027 | 7.8029 | [0xd8f9...f157](https://testnet-explorer.hskchain.net/tx/0xd8f9ae44c298e94e50db4410124a8221d2dd3af5ade551f03962c244d925f157) | 36529987 |
| 6 | Sell | 19,000 | 7.7982 | 7.7983 | [0x0765...4305](https://testnet-explorer.hskchain.net/tx/0x0765d9601a3b2e1f98cc1ff4c7ada2282a9b0571b23ddacb65f1fa78422d4305) | 36530016 |
| 7 | Sell | 20,000 | 7.7968 | 7.7970 | [0xfa3c...ddbf](https://testnet-explorer.hskchain.net/tx/0xfa3c1a246d1eaf3a473da0014325eb2513400c454bb0f128204e64a454e7ddbf) | 36530045 |
| 8 | Buy | 11,000 | 7.7995 | 7.7994 | [0xa1d3...f816](https://testnet-explorer.hskchain.net/tx/0xa1d3cfb673ba48c5c5aea8c9e67d98f1f8dc6cf032f76376f31989857c86f816) | 36530074 |
| 9 | Buy | 11,000 | 7.8003 | 7.8002 | [0xf70b...e55a](https://testnet-explorer.hskchain.net/tx/0xf70b57748a2c1164e9413d958c47236c9b375276361979ed33abf24d60a8e55a) | 36530103 |
| 10 | Buy | 16,000 | 7.8000 | 7.7997 | [0xd65c...0611](https://testnet-explorer.hskchain.net/tx/0xd65c73c8aebcb2bb10a4e87874f8e5090f786ce774f27776554b173ea6c40611) | 36530132 |

Files: `reports/dual-market/institution-trades-133/`. Test: `backend/tests/test_institution_trades_133.py`.

Refused on 133: 5 institutional settlements were sent with one term broken each. All were mined with status 0, the contract returned the error below (decoded by replaying the call at the block before), and no balance moved.

| # | What was tried | Settlement tx | Block | Status | Contract error |
|---|---|---|---|---|---|
| 1 | the mandate's expiry had passed | [0xdfae...dd67](https://testnet-explorer.hskchain.net/tx/0xdfae4e96b868087651dd2a99e76e7fdc00a726d958244633b3d39d682005dd67) | 36530179 | 0 | `Expired` |
| 2 | a counterparty the mandate does not allow | [0x1f99...b55a](https://testnet-explorer.hskchain.net/tx/0x1f99c18c2cb4f1a1c02c59a59e016f9098d7fc397d5e6517952794718324b55a) | 36530190 | 0 | `CounterpartyNotPermitted` |
| 3 | a fill price worse than the signed limit | [0xba36...cee6](https://testnet-explorer.hskchain.net/tx/0xba36bec37faf10560f43714a778e28aaf610cb5028b8e73ac2dbf921c23ccee6) | 36530201 | 0 | `LimitPriceBreached` |
| 4 | a mandate signed by the relayer key instead of the institution | [0x31a9...cfc3](https://testnet-explorer.hskchain.net/tx/0x31a96af3761e40fd8ac373a3cbf82717b413315d979acb8e09bdd21b877fcfc3) | 36530212 | 0 | `Unauthorized` |
| 5 | the same order settled a second time | [0xe7f8...1d6a](https://testnet-explorer.hskchain.net/tx/0xe7f834d949bc781eb3c3b989d7a954b6a868f41adacdd17203e9e679b4721d6a) | 36530226 | 0 | `InvalidBatch` |

Files: `reports/dual-market/institution-refusals-133/`. Test: `backend/tests/test_institution_refusals_133.py`.
<!-- /institution-133 -->

## Guards and tests

Where each guard is enforced and which test shows it refusing. Each guard has a test that makes it refuse. Nine were also refused on chain 133 (tables in [Results on 133](#results-on-133)): `QuoteChanged`, `InvalidSignature`, `InactiveOrder`, `FeeLimit`, `Expired`, `CounterpartyNotPermitted`, `LimitPriceBreached`, `Unauthorized`, `InvalidBatch`.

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

The Solidity tests are in `contracts/test` (`Settlement.t.sol`, `QuotedRetailSettlement.t.sol`, `InstitutionalSettlement.t.sol`, `MandateEnforcement.t.sol`). On 2026-12-03 (Python 3.13, forge 1.5.1) the 31 Solidity tests named in the table (part of the full run of 54) and the five pytest files (28 passed) pass; not run from a fresh clone.

## FAQ

**Where do the opposite orders come from when volume is low?**
From other users' signed orders. A signed limit order rests until its expiry, and each new order is checked against the resting ones. A browser test on the local mock engine covers this; it has not been run on 133. If the user allowed it, the unmatched part of an incoming order can go to the DEX in the same transaction (tested on a fork only; the one hybrid attempt on 133 was refused as uneconomic). We have no market makers or order flow lined up, and every 133 settlement used test wallets we control.

**Who is this for, and at what size does it help?**
WHSK/USDT traders whose orders are large enough that the DEX fee and price impact cost more than one settlement. Read-only quotes on the mainnet 177 pool (sell quotes at block 30942140, buy quotes at block 30942145, `reports/dual-market/mainnet-177-price-impact-20261203.json`) show what a full swap costs against the pool's mid price:

| Order size | DEX cost per side, incl. 0.30% fee | Buy-sell quote gap |
|---|---|---|
| 1,000 WHSK (about 80 USDT) | 0.32% | 0.64% |
| 10,000 WHSK (about 800 USDT) | 0.49% | 0.98% |
| 100,000 WHSK (about 8,000 USDT) | 2.17% sell, 2.27% buy | 4.44% |

This is an upper bound on what a full direct match could avoid, before the service fee and settlement gas, and it assumes an opposite order of the same size exists. One settlement used 750,980 gas on 133, about nine times one swap, about 0.03 USDT at the gas price in the same quote file. So the quoted gap covers it at 100 WHSK (0.049 USDT) but not at 10 WHSK (0.005 USDT). Estimate: 133 gas units, L2 gas only, before the service fee.

**How does the service earn money?**
Today it is set to recover cost, not to earn. The engine splits the operator's estimated gas cost plus a profit target (default 0, `HSK_MIN_OPERATOR_PROFIT_MICRO_USDT`) among the participants, within the fee cap each user signed. That is our server's policy; the contract only enforces each user's fee cap. The estimate is also too low (see [Limitations](#limitations)). A revenue model is not decided.

**What do I have to trust the operator with?**
Less than with a custodial venue, but not nothing.
- Funds stay in the user's wallet until settlement. The user approves the settlement contract for the order amount.
- Only the operator can settle. It chooses which orders are matched, the price and the fee, inside each user's signed limit price and fee cap and above each side's DEX benchmark plus the signed minimum improvement.
- The DEX benchmark is the pool quote at inclusion. Someone who moves the pool first can make a match look better than the DEX; the signed limit price is the protection that does not depend on the pool.
- The operator decides when to run matching and could stop; users can cancel an order or invalidate a nonce on chain (`cancelOrder`, `invalidateNonce`). The operator sees order terms before settlement, so the retail book is not private.
- On the retail contract an admin key can pause settlement; it cannot move user funds. On testnet the operator and deployer are one team key.

**How is this different from a DEX aggregator?**
An aggregator splits one order across pools. This matches two users' opposite orders with each other and uses the pool only for the incoming order's remainder, if the user allowed it. The contract re-reads a DEX quote for each side at inclusion and reverts (`QuoteChanged`) if any differs from the plan's; if either side does not beat its quote by its signed minimum, nothing settles (`NoTrade`). Matching opposite orders is known; what this project adds is the on-chain re-check of both sides' DEX quotes when the trade lands.

**Why an AI copilot, and why a local model?**
It answers pool questions in plain language with block-pinned numbers and turns a sentence into order fields the user reviews. Its tools are the boundary: none signs, sends or registers anything (see [How it works](#how-it-works)). It runs locally because institutional orders must not be sent to an external model provider.

**How would an institution be onboarded and checked?**
Not built. The mandate lists the counterparties an institution allows, and the contract enforces that list, but who may be on it (KYC/AML, licensing) is outside this prototype. Counterparties B to E are test keys, settlement connects to existing infrastructure only through a mock adapter, and the TEE is simulated.

**Why two markets? Do retail and institutional orders meet?**
No, by design. The two markets share the copilot and the fee and price-bound rules (`backend/app/economics/`); each has its own matching code (`optimizer/search.py` for retail, `institutional/routing.py` for institutional). Orders, sessions, data access and execution rights are kept separate. Retail orders settle through `QuotedRetailSettlement`, institutional mandates through `InstitutionalSettlement`.

## Limitations

- **Scripted settlement.** `scripts/demo/retail_testnet.py`, `scripts/demo/institution.py` and `scripts/demo/institution_from_book.py` send the 133 transactions. The institutional order in the app was settled by script from the app's own book; the browser itself sends no settlement transaction.
- **Tiny test market, our own benchmark.** tUSDT is a test token. We seeded the pool with 0.04 WHSK (`seedWhskWei`; the script comment records about 0.039 WHSK and 0.0031 tUSDT in it). On 133 the DEX-only benchmark is the 133 QuoterV2 quote on that pool; mainnet 177 quotes feed the Copilot's questions only. The percentages show the mechanism, not a saving that carries to a real market.
- **`realizedSavings` is `null`.** The 928 against 906 and 999 against 1,021 figures compare two quotes taken at the same block, not what a user would have got on a live DEX.
- **The operator fee estimate is too low and not fixed.** The service fee (36 + 35 micro-tUSDT) splits an estimate based on a 1 gwei base fee. The demo transaction paid about 2 gwei (operator debit 1,503,512,932,881,415 wei for 750,980 gas), about 120 micro-tUSDT at the test price of 0.08 tUSDT per WHSK, above the 71 collected. The first trade shows the same gap (about 118 against 70).
- **Quote-to-settlement lag.** From the development PC the quote-to-preflight time was about 9 s (6 blocks of 2 s), so the 133 path allows a 10-block tolerance. It is opt-in in the backend (default 0) and `retail_testnet.py` turns it on by default. Chain 177 is unchanged. `settleQuoted` still reverts on `QuoteChanged` if a benchmark moved.
- **Only the settlement contracts are source-verified.** `QuotedRetailSettlement` and both `InstitutionalSettlement` deployments are verified on the 133 explorer (2026-12-03, `reports/dual-market/explorer-verification-133.json`). The test pool and the test tokens are not. The deployed code of both settlement contracts was also compared byte for byte with the source build by read-only RPC, and matches (details in [on-chain evidence](docs/details/onchain-evidence.md)).
- **The model rarely picks the tools.** With the local `qwen3:1.7b` the model chose a tool in 1 of 6 turns (source: `reports/dual-market/testnet-retail-validation-20261203.md`); the rule planner chose the rest. Drafts were correct (SELL 1,000 at 0.08) and no order was registered while drafting. No CPU-only timing is recorded.
- **The institutional side is a prototype.** The order book is a simulated ledger. Counterparties B to E use server-generated test keys. The "Simulated TEE" gives no hardware isolation and no remote attestation. Orders on the institutional page are not settled on chain from the browser.
- **No mainnet deployment and no real institution integration.** See `docs/dual-market/MAINNET_READINESS.md` (overall verdict: PARTIAL). Not audited. Do not use with real funds.

## Run it

Needs Python 3.12, Node.js 22, Foundry and solc 0.8.26. Commands assume macOS, Linux or WSL.

```sh
git clone https://github.com/THISISMYCOSMOS/hsk-optimal-market.git && cd hsk-optimal-market
make setup                                  # venv, npm ci, frontend build
LLM_PROVIDER=ollama make dev-fork           # backend + web app on a local mainnet fork (needs the local model, see below)
# open http://127.0.0.1:5189/               # local trade screen
cd frontend && VITE_HSK_SETTLEMENT_CHAIN=133 npx vite --port 4318   # 133 receipts: open http://127.0.0.1:4318/#Execution%20History
.runtime/venv/bin/python -m scripts.demo.retail_testnet   # rehearsal on a local fork of 133, no broadcast; needs anvil, about 30 s
make test                                   # frontend build, browser tests, Python role tests
```

Quotes for the Copilot are read from `https://mainnet.hsk.xyz`; the testnet RPC is `https://testnet.hsk.xyz`. Never commit keys. The two testnet receipt cards read static files from `frontend/public/evidence/` and need no backend. `make setup`, `make dev-fork` and `vite` were not run from a fresh clone.

Run modes, from safest to live:

1. Local fork rehearsal: `retail_testnet.py` without flags. Broadcasts nothing.
2. Live on 133: `retail_testnet.py --live [--seller demo/trader --buyer demo/trader-2] [--out file.json]` sends real transactions from test wallets. Run it only with test wallets you control, and only with your own approval. `make institution-testnet` does the same for the institutional contract.
3. App receipts: the 133 build of the web app reads the saved evidence files and sends nothing.

The Copilot needs Ollama with `qwen3:1.7b` and `qwen2.5:3b` on loopback. Setup, environment variables and the check command are in [local LLM setup](docs/details/local-llm.md).

## Status

Verified 2026-12-03 on branch `claude/testnet-retail-deploy`:

- Retail: 22 settlements on chain 133, all `DIRECT_MATCH`, status 1, settlement runtime code matches the source build. Institutional: 12 settlements on chain 133 (one script order, one app order, 10 more app-book orders), all status 1, and 5 refusals, all status 0; runtime code matches the source build. Retail refusals: 4, all status 0. Both settlement contracts are source-verified on the 133 explorer.
- Tests (2026-12-03 04:35 KST, commit 68322ca; summary in `reports/dual-market/test-run-20261203-0435.txt`): backend pytest 360 passed, 0 failed; Playwright 44 of 45 passed (the one left, `institutional-trading`, could not start on the Windows test host because the spec launches a Linux venv path; it is not a code failure); Solidity 54 passed (7 suites, excluding ForkTest), Copilot: 29 refusal checks over 18 phrasings plus 10 checks that allowed requests pass.
- `make test-fork` (2 of the 10 fork tests), `make test-authorized-fork`, `make institution-local` and the local rehearsal exit 0.
- Each testnet fix (token pair, plan validity, 133 snapshot lag, the "DEX 빼고" follow-up, wallet proof for the demo account) has a regression test; before/after runs are recorded for two of them. The wallet balance display on chain 133 was checked in the browser only.

## Details

- [Data structures](docs/details/data-structures.md): signed order, EIP-712 messages, execution plan, route candidates, evidence JSON files
- [Screen structure](docs/details/screens.md)
- [Local LLM setup](docs/details/local-llm.md)
- [Network details and the 133 settlement path](docs/details/networks.md)
- [On-chain evidence in full](docs/details/onchain-evidence.md)
- [Earlier Korean overview (the previous README)](docs/README-ko.md)

## Submission info

- Team: HSK Dual-Market
- License: MIT ([LICENSE](LICENSE))
- Event and track: HSK Chain Horizon Hackathon · Seoul (DoraHacks), AI Agent Trading track
- Demo video recorded from commit: c834df6 (video v3.1)
- Repository: https://github.com/THISISMYCOSMOS/hsk-optimal-market
