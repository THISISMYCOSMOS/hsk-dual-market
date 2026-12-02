# HSK OptimalMarket demo 133 — timeline

**v3.1 (2026-12-03):** same captures as v3, no new recording. Subtitles revised (problem first, Copilot limits, quote
re-check, signed mandate, verifiable close; product name HSK OptimalMarket); no corner badges in the subtitle band; synthetic
pointer glides cut out and no pointer parked on figures (held frames instead); explorer shown as a plain static crop;
plain closing card; cuts placed on clicks and results; the Copilot section is shorter and the institutional scenes longer.
The "Environment" column below is documentation only; it is not drawn on screen. Earlier renders are kept as
`OptiMarket-Demo-133-v3.mp4`, `-v2.mp4` and `-v1.mp4`.

Rendered from `capture/timeline.json` by `scripts/demo/hackathon-133/render-video.cjs`. 100.1 s, 1920x1080, 30 fps, no audio.
Source offsets are seconds into each raw capture; crops are w:h:x:y in source pixels, scaled to fill the 1920x1000 picture.

Filled values: pool block = 30941311 (mainnet 177, from the Sources panel); retail tx = 0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999, block 36521165;
seller got 0.000928 tUSDT vs DEX 0.000906 tUSDT (+2.4 %), buyer paid 0.000999 tUSDT vs DEX 0.001021 tUSDT (-2.2 %), after fees (from the 133 app's retail receipt card).
Institutional tx = 0xfecec824c813df00065ceca58ea2bde002dc21ffe5a144caf95de55ed05e38d4, block 36526290; institution wallet 0x060710F37Dc3EBD0755d43522828098524911Aa1: -10,000 test USD, +78,000 test HKD
(balanceOf at blocks 36526289 and 36526290, equal to `reports/dual-market/institution-book-133.json` walletDeltas).

| Time | Scene | Environment | Source @ offset | What is on screen / edit | Subtitle |
|---|---|---|---|---|---|
| 0:00-0:03.3 | Problem and idea | Local mock engine | `local/home.png` | retail home, still | Two opposite DEX swaps each pay the spread and price impact. |
| 0:03.3-0:06.7 | Problem and idea | Local mock engine | `local/local.mp4` @ 0.00 s | retail home (recording start, before the pointer moves) | HSK OptimalMarket matches them when both beat the DEX quote. |
| 0:06.7-0:10.4 | AI Copilot: pool question | Local mock engine | `local/local.mp4` @ 3.80 s | question typed into the Copilot, Send | First I ask the AI Copilot about the WHSK pool. |
| 0:10.4-0:11.4 | AI Copilot: pool question | Local mock engine | `local/local.mp4` @ 21.28 s | answer arrives; 13.769 s of the 14.769 s model/tool wait cut | First I ask the AI Copilot about the WHSK pool. |
| 0:11.4-0:12.5 | AI Copilot: pool question | Local mock engine | `local/local.mp4` @ 22.25 s | answer | It only reads the live mainnet pool, here at block 30941311. |
| 0:12.5-0:15.4 | AI Copilot: pool question | Local mock engine | `local/local.mp4` @ 25.45 s | Sources clicked: chain 177, block (scroll and pointer glide cut) | It only reads the live mainnet pool, here at block 30941311. |
| 0:15.4-0:20.8 | AI Copilot: draft and confirm | Local mock engine | `local/local.mp4` @ 30.55 s | draft request typed, Send | Then I ask it for a draft: sell 1,000 WHSK, minimum 0.08. |
| 0:20.8-0:23.4 | AI Copilot: draft and confirm | Local mock engine | `local/local.mp4` @ 38.05 s | draft card arrives (2.092 s of the 2.462 s reply wait cut) | Then I ask it for a draft: sell 1,000 WHSK, minimum 0.08. |
| 0:23.4-0:23.9 | AI Copilot: draft and confirm | Local mock engine | `local/local.mp4` @ 41.15 s | Final order form conditions clicked | Confirming only fills the form. The Copilot cannot sign or send. |
| 0:23.9-0:26.1 | AI Copilot: draft and confirm | Local mock engine | `local/local.mp4` @ 45.22 s (held frame) | held frame: conditions open, pointer on Confirm selected changes (3.3 s with the pointer over the rows cut) | Confirming only fills the form. The Copilot cannot sign or send. |
| 0:26.1-0:27.9 | AI Copilot: draft and confirm | Local mock engine | `local/local.mp4` @ 45.22 s | Confirm clicked; the form's minimum price shows 0.08 | Confirming only fills the form. The Copilot cannot sign or send. |
| 0:27.9-0:33.6 | Small order: no better route | Local mock engine | `local/local.mp4` @ 49.85 s | quantity 10, Get quote -> 0 USDT savings, 100% DEX, quote only | At 10 WHSK no match beats the DEX: quote only, nothing settles. |
| 0:33.6-0:38 | Operator script on testnet 133 | Testnet 133 | `terminal/terminal.mp4` @ 2.00 s (held frame) | command and its recorded output (static page; held frame) | Now a real testnet trade, sent by our script with test keys. |
| 0:38-0:43.7 | Operator script on testnet 133 | Testnet 133 | `terminal/terminal.mp4` @ 3.86 s | settlementTx / receiptStatus / block / route highlighted | This 0.012 WHSK match settled: status 1, block 36521165. |
| 0:43.7-0:48.3 | Retail receipt in the 133 app | Testnet 133 | `testnet/card.mp4` @ 1.43 s crop 1536:800:360:4 | receipt card, pointer resting on the tx link it later clicks | The contract re-reads both DEX quotes; if one moved, it reverts. |
| 0:48.3-0:52.5 | Retail receipt in the 133 app | Testnet 133 | `testnet/card.mp4` @ 6.01 s crop 1536:800:360:4 (held frame) | same frame held (the recorded pointer then glides to the figures; left out) | After fees, the seller got 2.4% more than the DEX quote. |
| 0:52.5-0:55.5 | Retail receipt in the 133 app | Testnet 133 | `testnet/card.mp4` @ 6.01 s crop 1536:800:360:4 (held frame) | same frame held | And the buyer paid 2.2% less. |
| 0:55.5-0:58.7 | HashKey testnet explorer | Testnet 133 | `testnet/explorer-v2.mp4` @ 1.00 s crop 1760:704:150:44 (held frame) | explorer tx page, static crop on hash / Status Success / Block (no zoom; pointer outside the crop) | The public explorer agrees: Success, same block. |
| 0:58.7-1:03.3 | HashKey testnet explorer | Testnet 133 | `testnet/explorer-v2.mp4` @ 6.37 s crop 1760:916:150:44 | Token transfers tab clicked; WHSK and tUSDT rows load | Token transfers: WHSK and tUSDT change hands in one transaction. |
| 1:03.3-1:06.8 | Institutional order in the app | Local app · institutional book | `institution/institution-book.mp4` @ 1.85 s crop 1488:775:216:0 | Institutional tab, USD / HKD, order book: Best bid 7.8 / 10000 | One institution is already bidding: 10,000 USD at 7.80 HKD. |
| 1:06.8-1:07.7 | Institutional order in the app | Local app · institutional book | `institution/institution-book.mp4` @ 5.30 s crop 1488:775:216:0 (held frame) | held frame: order book open, pointer on the Order book toggle | One institution is already bidding: 10,000 USD at 7.80 HKD. |
| 1:07.7-1:11 | Institutional order in the app | Local app · institutional book | `institution/institution-book.mp4` @ 6.20 s crop 1488:775:216:0 | Sell clicked, 10,000 and 7.79 typed (glide to Sell cut) | A second institution sends a private sell: 10,000 USD, 7.79 limit. |
| 1:11-1:11.6 | Institutional order in the app | Local app · institutional book | `institution/institution-book.mp4` @ 9.51 s crop 1488:775:216:0 (held frame) | held frame: pointer on Place order | A second institution sends a private sell: 10,000 USD, 7.79 limit. |
| 1:11.6-1:12.1 | Institutional order in the app | Local app · institutional book | `institution/institution-book.mp4` @ 9.51 s crop 1488:775:216:0 | Place order clicked | A second institution sends a private sell: 10,000 USD, 7.79 limit. |
| 1:12.1-1:17.1 | Institutional order in the app | Local app · institutional book | `institution/institution-book.mp4` @ 10.05 s crop 1488:775:216:0 | Your orders: Sell 10000 USD Matched; order assistant: FILLED | It fills at the bid's 7.80. The app shows Matched. |
| 1:17.1-1:25.1 | Settled on chain 133 | Testnet 133 | `institution/institution-chain.mp4` @ 0.00 s | left: app at Matched / FILLED; right: explorer tx page (still from before the pointer glide), Success, block 36526290 | Settled on chain 133 under its signed mandate: Success, block 36526290. |
| 1:25.1-1:32.1 | Settled on chain 133 | Testnet 133 | `institution/institution-chain.mp4` @ 8.00 s | right: balanceOf the institution wallet at blocks 36526289 and 36526290 (-10,000 test USD, +78,000 test HKD) | The institution's wallet: 10,000 test USD out, 78,000 test HKD in. |
| 1:32.1-1:35.9 | Closing | Testnet 133 | `terminal/closing.png` | plain closing card: both settlement txs and the repo URL | Two trades settled on HashKey testnet 133: retail and institutional. |
| 1:35.9-1:40.1 | Closing | Testnet 133 | `terminal/closing.png` | closing card | Both are public. Check them on the explorer, read-only. |
