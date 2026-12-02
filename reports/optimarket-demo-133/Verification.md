# OptiMarket demo 133 — verification

**Current file is v3.1 (100.1 s); see "v3.1 changes" at the end.** Earlier sections describe v1 and v2 (120 s) and v3 (103.9 s), kept as `OptiMarket-Demo-133-v1.mp4`, `-v2.mp4` and `-v3.mp4`. The product is now named HSK OptimalMarket; file names keep "OptiMarket".

Recorded 2026-12-03 from commit `5d063c7` (branch `claude/testnet-retail-deploy`). No blockchain transaction was sent while recording.

## File checks
- `OptiMarket-Demo-133.mp4`: H.264 High, yuv420p, 1920x1080, 30 fps, 3600 frames (= 120.0 s; the container reports 119.9993 s), 4.7 MB.
- `English.srt`: 14 cues, cut points at 0:05, 0:18, 0:36, 0:44, 1:02, 1:22, 1:30, 1:44, 1:52 as in `outputs/데모_시나리오_v3.md`. Subtitle wording is the scenario's, with values filled in.
- One frame per scene was extracted with ffmpeg and checked by eye: subtitles readable, no keys, passwords or `.env` content on screen. Only public addresses and tx hashes are shown.

## What each scene proves
| Time | Scene | Shows |
|---|---|---|
| 0:00-0:05 | Retail home | The local app, Market tab. The UI labels the engine "Local order book" (MOCK mode). |
| 0:05-0:18 | Copilot pool question | The question is typed and sent. The local model `hsk-trade-cpu` (Ollama, CPU cores 0-3, nice 10) chose `get_pool_state`, `get_pool_activity` and `get_price_impact`. Sources show HashKey Chain Mainnet, chain 177, block 30941311. |
| 0:18-0:36 | Draft and confirm | The Copilot returns SELL 1000 at 0.08. "Final order form conditions" is opened and confirmed. Minimum sale price goes from empty to 0.08. No `POST /engine/orders` request was made during the whole session. |
| 0:36-0:44 | Trade result | Selling 10 WHSK at a minimum of 0.08 gives 0 USDT net savings and "Original route estimate · Quote only", with 100% DEX. API status: `Original route priced`. |
| 0:44-1:02 | Terminal | Replays the real JSON output of the earlier live run (`live_demo.log`). It matches `reports/dual-market/retail-testnet-trade-demo.json`: settlementTx 0x4513…b999, receiptStatus 1, block 36521165, route DIRECT_MATCH. The screen says "recorded output of the live run". |
| 1:02-1:30 | 133 app receipt | Header "Settlement: HashKey Testnet 133". The retail receipt card shows the same tx, 36521165 / Success, the seller and buyer rows with their DEX-only benchmarks, and the card note. |
| 1:30-1:44 | Explorer | The card's tx link was clicked. testnet-explorer.hskchain.net shows the same hash, Status Success and Block 36521165. |
| 1:44-1:52 | Institutional receipt | The 133 app's institutional card: tx 0xb67c…a1ac, 36431008 / Success. |
| 1:52-2:00 | Closing card | A still showing the tx, block/status and route above. |

## Edits (cuts) and differences from the scenario
- **Wait cuts.** About 13.8 s of the 14.8 s Copilot model and tool wait after Send (pool question) is cut. The draft reply (2.5 s) is shown uncut. The explorer page-load wait is cut: recording starts once Success is shown. The scenario's terminal "wait cut" is moot because no run was made. The terminal reveals the recorded output line by line, and the `setupTxs` and `report` blocks are collapsed into dim "… lines not shown …" markers.
- **Chain label: "Local mock engine", not "Local fork 31337".** The backend ran in `HSK_EXECUTION_MODE=MOCK` (`/engine/agent/status` → mode MOCK, chainId null), and the UI shows "Local order book". So the label was changed to match what is shown.
- **"No Better Route" does not appear on screen.**
  - In the Market tab's MOCK simulation, every quote adds a synthetic counter-order: 60% of the quantity at 0.084. So "no counterparty" cannot be produced from the UI.
  - With the draft's 1,000 WHSK at 0.08 the result is "Route Found" (+0.35 USDT), which would contradict the subtitle.
  - The recording therefore changes the quantity to 10 WHSK on screen. There the 6 WHSK counter-order saves less than its costs, and the app shows 0 USDT savings, "Original route estimate · Quote only", 100% DEX, and the status line "Original route priced".
  - The backend's literal `No Better Route` status exists only on other endpoints (unfilled resting orders, the live/route-preview paths), which this flow does not reach.
- **Draft model path.** For the draft turn the model call returned no tool choice (`plannerError: MODEL_TOOL_SELECTION_UNAVAILABLE`, 1 LLM call). The server-selected `prepare_order` tool produced the proposal. The pool turn was fully model-selected.
- **Terminal command.** The line shown is the one the scenario specifies. The actual run also passed `--out reports/dual-market/retail-testnet-trade-demo.json`, and its wallet-directory environment variable is not shown.
- **133 app view.** The Execution History page's top card shows "Execution API 502" because the 133 dev server on :4318 has no execution backend behind it. The recording starts scrolled to the retail receipt card, so that card is not in the video. Nothing in the app was modified. Only the explorer zoom is a visual CSS scale.
- **Holds.** The 1:02-1:30 and 1:44-1:52 scenes are real recordings with longer pointer holds. A few scenes end with up to 1 s of the last frame frozen (no-route, terminal).

## How it was produced
`scripts/demo/hackathon-133/`: `capture-local.cjs` → `capture-terminal.cjs` → `capture-testnet.cjs` → `timeline-133.cjs` → `render-video.cjs`. These are adapted copies of the teammate's `scripts/demo/hackathon/` record and render pipeline. The pages were captured at 1280x667 with device scale 1.5, which gives 1920x1000 frames above the 80 px subtitle band. Raw capture evidence and the render manifest are in `capture/`.

## v2 changes (2026-12-03): honesty fixes from review
`OptiMarket-Demo-133.mp4` was re-rendered from the same raw captures. Every cut, scene length and the total length are unchanged (120.0 s, 1920x1080, 30 fps, 3600 frames, 5.7 MB; ffprobe duration 119.999). The previous render is kept as `OptiMarket-Demo-133-v1.mp4`. Only subtitle text changed, except the explorer scene (last row).

| Cue | v1 | v2 | Why |
|---|---|---|---|
| 0:10-0:18 | Read from mainnet 177 at block 30941311. Read-only. | Pool data from mainnet 177, block 30941311. Read-only. Model wait cut. | Discloses the cut model wait. |
| 0:36-0:44 | No route beats the DEX after costs, so nothing settles. | I try a small order, 10 WHSK. No match beats the DEX after costs: quote only, nothing settles. | States that the order size was changed to 10 WHSK and that this is a quote only. |
| 0:44-0:52.4 | A separate 0.012 WHSK test order. The operator script settles it on testnet 133. | A separate 0.012 WHSK test order, settled earlier on testnet 133 by the operator script. Recorded output. | The terminal replays recorded output; it was not run live. |
| 1:08-1:22 | Seller received 0.000928 tUSDT; the DEX quote was 0.000906 tUSDT. Buyer paid 0.000999 tUSDT; the DEX quote was 0.001021 tUSDT. | Seller received 2.4% more than the DEX quote. Buyer paid 2.2% less. Both after fees. | Readable on one line. 0.000928 / 0.000906 = +2.43%; 0.000999 / 0.001021 = -2.15%. Amounts are the receipt card's, after the service fee. |
| 1:22-1:30 | These compare against a DEX quote. They are not measured savings. | Quote comparison on a tiny pool we seeded. It shows the mechanism, not the size of a real saving. | Says what the pool is and what the numbers do not show. |
| 1:44-1:52 | An institutional order was settled on 133 the same way. | An institutional order was also settled on 133 by script. Tx 0xb67ca269, Success. | Names the tx and the script; drops "the same way". |
| 1:52-2:00 | Settled by script, shown in the app. tUSDT is a test token. We seeded the pool. | One transaction on HashKey testnet 133: both sides beat the DEX quote. Settled by script, test token, pool seeded by us. | The closing claim now matches the evidence. |
| 1:30-1:44 | Same tx on the HashKey testnet explorer. Status Success. | Same tx on the HashKey testnet explorer: Success. WHSK and tUSDT move between the two wallets in one transaction. | The scene was re-recorded (below). |

Explorer scene re-recorded (`capture-explorer-transfers.cjs`, read-only page view of the public explorer, no wallet, no transaction). The Token transfers tab was checked first: it lists Wrapped HSK 0.012 from 0x09EF4cA0...256D, tUSDT 0.000999 from 0xe40097B5...E3985, tUSDT 0.000928 to 0x09EF4cA0...256D, WHSK 0.012 to 0xe40097B5...E3985, and two fee transfers (0.000036 and 0.000035 tUSDT) to 0x82E842F3...1Ea4. Both wallets are named exactly. The transfers pass through the settlement contract 0xC475AeFe...a695 (it is the other side of each of the four main rows), so "between the two wallets" holds for the net effect, not as a direct transfer. The scene now shows about 5.7 s on Status / Block (zoomed), then the Token transfers tab. The first 1.7 s (card link click) are unchanged. Evidence: `capture/explorer-v2-evidence.json`.

Frame checks (one frame inside each changed cue, bottom band): all subtitles are one line, fully inside the frame, none cut off. The longest cues (1:30 and 1:52) fit on one line with the renderer's font step-down; I did not measure the font size that was applied. Frames at 0:14, 0:40, 0:48, 1:15, 1:26, 1:40, 1:48, 1:56.

Also added: `docs/media/copilot-pool.gif`, `draft-apply.gif`, `receipt-to-explorer.gif` (960 px wide, 12 fps, from the raw captures without the subtitle band, built by `scripts/demo/hackathon-133/make-gifs.cjs`).

## v3 changes (2026-12-03): real-demo edit and institutional scenes
`OptiMarket-Demo-133.mp4` is now v3: H.264 High, yuv420p, 1920x1080, 30 fps, 3117 frames (ffprobe 103.899 s), 3.2 MB, no audio track. v2 is kept as `OptiMarket-Demo-133-v2.mp4`. `English.srt` has 20 cues of at most 12 words; the one scope line is cue 7 (0:40.7). `Timeline.md` lists every shot with its source offset and crop. No chain transaction was sent; the only network calls were a read-only explorer page view and `eth_call` / `eth_getTransactionReceipt` / `eth_chainId` to `https://testnet.hsk.xyz`.

| Time | Scene | What it shows | Source |
|---|---|---|---|
| 0:00-0:04 | Retail home | unchanged still, shorter | `local/home.png` |
| 0:04-0:16 | Pool question | as v2; the answer shots carry the label "model wait cut" instead of saying it in the subtitle | `local/local.mp4` |
| 0:16-0:33.2 | Draft and confirm | as v2; the confirm shot now ends 1 s after the form shows 0.08 | `local/local.mp4` |
| 0:33.2-0:40.7 | No better route | as v2, 0.5 s shorter | `local/local.mp4` |
| 0:40.7-0:50.4 | Operator script (changed) | **No typing.** The real command and the recorded JSON are on screen from the first frame in a centred terminal window labelled "recorded output of the live run"; after 3.8 s settlementTx / receiptStatus / block / route are highlighted. 9.6 s instead of 18 s. | `capture-terminal.cjs` (v3), same `live_demo.log`, checked against `reports/dual-market/retail-testnet-trade-demo.json` |
| 0:50.4-1:03.6 | Retail receipt (changed) | Cropped to the retail receipt card only (crop 1536:800:360:4): the empty left sidebar and the institutional card below are out of frame; the card is centred. Three shots: tx link, seller row, buyer row. The card's own note (test-only tUSDT, self-seeded pool) is visible throughout. | `testnet/card.mp4` |
| 1:03.6-1:12.9 | Explorer (changed) | Card link click (same crop), then the explorer page cropped to its main column (1760:916:150:44): Success and Block 36521165, then the Token transfers tab with the WHSK and tUSDT rows. The recorded CSS zoom of v2 is left out. | `testnet/card.mp4`, `testnet/explorer-v2.mp4` |
| 1:12.9-1:24.2 | **A. Institutional order in the app (new)** | Institutional tab, USD / HKD. The order book shows Best bid 7.8, 10000 (a resting Buy 10,000 USD at 7.80 placed before recording from a separate browser context). Sell is selected, 10,000 and 7.79 typed into the form, Place order; "Your orders" shows Sell 10000 USD **Matched** and the order assistant shows **FILLED**, remaining quantity 0. Cropped to the app box (1488:775:216:0). | `capture-institution-book.cjs` recording `institution-book.mp4`; markers in `capture/institution-book-timeline.json` |
| 1:24.2-1:36.2 | **B. Settled on chain 133 (new)** | Split frame. Left "App": the Matched card and the FILLED card, cut from the app's still at the matched moment. Right "Chain 133 · institution wallet": first the public explorer tx page for 0xfece…38d4 (Success, Block 36526290), then a read-only balance panel: `balanceOf(0x060710F37Dc3EBD0755d43522828098524911Aa1)` at blocks 36526289 and 36526290 gives test USD 10,000 → 0 (**-10,000**) and test HKD 0 → 78,000 (**+78,000**), receipt status 1. | `capture-institution-chain.cjs`; evidence `capture/institution-chain-evidence.json` |
| 1:36.2-1:44 | Closing (changed) | Centred card with both settlement txs: retail match (0x4513…b999, block 36521165, Success) and the institutional order from the app (0xfece…38d4, block 36526290, Success), plus one small footnote line (test tokens and keys, self-seeded pool, operator script). | `capture-terminal.cjs` (closing page) |

Checks behind scene B, asserted at capture time and again in `timeline-133.cjs`: chain id 133; receipt status 1 and block 36526290 for 0xfecec824c813df00065ceca58ea2bde002dc21ffe5a144caf95de55ed05e38d4; the explorer page text "Success" and block link "36526290"; balance changes equal to `reports/dual-market/institution-book-133.json` `settlement.walletDeltas` for the institution wallet (-10000 USD units, +78000000000 micro-HKD). The demo tokens emit no Transfer events, so the explorer's Token transfers tab is not shown or claimed for this tx; the balance check is used instead. Asset token 0xa065D72cD7C48e4f8Ad4e65f1EdCA59da7a50F48 is read with 0 decimals (1 unit = 1 USD), cash token 0x1F96Ab284c1a4FD9Cc3B1F261A31416c2dFb48Fa with 6 (micro-HKD).

Subtitle claims and their evidence: +2.4 % is 0.000928/0.000906 - 1 and -2.2 % is 1 - 0.000999/0.001021, amounts after the service fee (receipt card, asserted in `timeline-133.cjs`); "status 1, block 36521165" from the recorded output; "Matched" from the app's "Your orders" text; "-10,000 / +78,000" from the balance check. The scope line ("Testnet only: test tokens and keys; our operator script sends settlement.") covers both runs: in the institutional run the institution and counterparty keys are test keys held by `scripts/demo/institution_from_book.py`, and the operator relays the settlement. The closing says both trades settled on chain; it does not say both sides beat the DEX (at this size operator gas exceeded the fees).

What a viewer may notice:
- In scene A, before Sell is selected the order form still shows Buy / 10,000 / 7.81. That is the form, not an order; the resting bid is the order-book row "Best bid 7.8 / 10000".
- The order assistant's reply line is in Korean ("주문이 체결됐습니다.", "the order has been filled"), as the app rendered it.
- The explorer pages show relative times ("52m ago", "18m ago") from when they were captured.
- The form fields in scene A and the order-assistant prompts are typed by the recording script into the real app inputs; no typing effect is added in the edit.

Frame checks (ffmpeg -ss on the final file, each frame viewed): scene middles at 0:02, 0:10, 0:24.6, 0:37, 0:45.5, 0:57, 1:08.1, 1:18.3, 1:29.95, 1:39.95, plus 0:42, 1:04.4, 1:05.8, 1:08.5, 1:14.6, 1:22.5, 1:33. Every scene's content is centred horizontally; the receipt card has nothing else in frame; subtitles are one line in the bottom band and never overlap the picture; text in the cropped shots is readable at 1080p. At 1:08.1 the Token transfers tab is still loading (skeleton rows); the rows are in at 1:08.5.

Raw v3 captures (terminal, closing still, institution recordings) were made into the editor's scratch capture folder alongside copies of the v2 raw captures in `.runtime/optimarket-133`; `capture/` here holds the manifest and the evidence JSONs only.

## v3.1 changes (2026-12-03): review advice, same captures
`OptiMarket-Demo-133.mp4` is now v3.1: H.264 High, 1920x1080, 30 fps, 3004 frames (ffprobe 100.133 s), 3.0 MB, no audio. v3 is kept as `OptiMarket-Demo-133-v3.mp4`. Nothing was recorded again and no network call was made: every shot is cut from the v3 raw captures. Two derived images were rebuilt from them: the split-screen frame (`capture-institution-chain.cjs` with `COMPOSE_ONLY=1`) and the closing card (`capture-terminal.cjs` with `CLOSING_ONLY=1`). `English.srt` has 21 cues of at most 12 words. The product name in subtitles and on the closing card is "HSK OptimalMarket"; **the UI header shows the earlier name HSK Dual-Market**.

Evidence for the new subtitle claims (cited, not re-run in this session):
- "The contract re-reads both DEX quotes; if one moved, it reverts." (0:43.7) `settleQuoted` is in `contracts/src/QuotedRetailSettlement.sol`. It re-quotes every leg at inclusion and reverts `QuoteChanged` if a quote differs from the pinned benchmark. `contracts/test/QuotedRetailSettlement.t.sol` has four tests that move a DEX rate after pricing and expect `QuoteChanged` with nothing moved (balances, fills and the executed flag checked by `expectNoEffect`): `testQuoteChangedOnPrimaryLegReverts`, `testQuoteChangedOnCounterpartyLegReverts`, `testQuoteChangedOnHybridPlanReverts`, `testHybridRateMoveAfterPinningReverts`. The retail tx 0x4513…b999 calls this function: its input starts with selector `0xfb4adac9` (read-only `eth_getTransactionByHash`), which is `settleQuoted` in `contracts/out/QuotedRetailSettlement.sol/QuotedRetailSettlement.json`, sent to 0xC475AeFe…a695.
- "Confirming only fills the form. The Copilot cannot sign or send." (0:23.4) `backend/tests/test_copilot_guardrails.py` (sign / place / send requests are refused with the reason, in both the retail and the institution chat), and README "How it works" item 1: the Copilot has read tools and one draft tool (`prepare_order`), and no tool to register, sign, send or fill an order.
- "A second institution sends a private sell" (1:07.7): README Flow 2 calls the institutional order a private limit order that matches inside the app's book.
- "Settled on chain 133 under its signed mandate" (1:17.1): `reports/dual-market/institution-book-133.json` `settlement.authorizedBy` = "Institution key · EIP-712 mandate (limit price, quantity, expiry, counterparties) checked on-chain" (asserted in `timeline-133.cjs`).

Presentation changes:
1. **No corner badges.** The subtitle band shows only the subtitle (`cornerLabels: false` in the manifest). The network is said in the subtitles ("live mainnet pool", "a real testnet trade", "chain 133"). The Copilot answer's model-wait cut and the local mock engine are listed in `Timeline.md` only (column "Environment"), no longer on screen.
2. **Pointer.** Synthetic glides are cut out: to the Copilot input (3.4-3.8 s of `local.mp4`), the scroll and glide to Sources, the glide to Sell, and the glide after the tx-link hover. Where the recorded pointer would sit on figures, a held frame from the moment before is used: receipt card (pointer on the tx link, the thing it clicks), Final order form conditions (the panel opens under the pointer; held on the Confirm button instead). Explorer stills are cropped above the recorded pointer, and the split-screen explorer half uses the frame from before the pointer glided to "Success". Remaining pointers are on what was just clicked or is clicked next (Send, Get quote, Order book toggle, input fields, Place order, Token transfers tab). At 0:13 it rests next to the Sources block number, where the Sources toggle was clicked.
3. **No zoom.** The explorer is shown as a plain static crop (full column width, padded with the page's own white). The recorded CSS scale(1.8) is not used anywhere.
4. **Holds.** The longest unchanging stretches are the opening home (6.7 s, two cues), the receipt card (11.9 s, three cues), the split screen (8 s explorer + 7 s balance panel) and the closing card (8 s, two cues). Each has a subtitle being read. The closing card is plain: the name, the two tx hashes with their blocks, and https://github.com/THISISMYCOSMOS/hsk-dual-market.
5. **Split-screen labels** "App" / "Chain 133 · institution wallet" are now 14 px grey on the page background (no strip, no divider).
6. **Pacing.** Cuts sit on clicks and results: Send, the answer arriving, Sources opening, the draft card arriving (2.1 s of the 2.46 s reply wait cut), Confirm, Get quote, the highlight, the tab click, Matched. The Copilot section went from 29.2 s to 21.2 s; the institutional scenes from 23.3 s to 28.8 s. The opening grew from 4 s to 6.7 s so the two opening cues can be read. In scene A, two short holds (0.9 s on the open order book, 0.6 s with the pointer on Place order) bring cues 15 and 16 to 4.4 s each.

Frame checks on the final file (ffmpeg -ss, each viewed): contact sheet every 3 s from 0:01.5 to 1:37.5 plus 1:39.5 (34 frames); scene middles and the middle of each changed cue at 0:01.6, 0:05.0, 0:09.0, 0:13.4, 0:21.4, 0:23.6, 0:24.6, 0:26.4, 0:30.7, 0:35.8, 0:40.8, 0:46.0, 0:50.4, 0:57.1, 1:01.0, 1:05.5, 1:09.9, 1:11.6, 1:14.6, 1:21.1, 1:28.6, 1:34.0, 1:38.0. No badge in any frame, no pointer on a figure, subtitles on one line inside the band, content centred.
