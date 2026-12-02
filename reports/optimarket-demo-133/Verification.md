# OptiMarket demo 133 — verification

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
