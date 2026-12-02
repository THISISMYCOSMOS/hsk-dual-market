# OptiMarket demo 133 — timeline

**v3 (2026-12-03):** institutional scenes rebuilt (order placed and matched in the app, then its settlement on chain 133
with the institution wallet's balance change); terminal scene shortened with no typing animation; receipt, explorer and
app shots cropped so their content is centred; subtitles rewritten as short spoken lines with one scope line. v2 is kept as
`OptiMarket-Demo-133-v2.mp4`, v1 as `OptiMarket-Demo-133-v1.mp4`.

Rendered from `capture/timeline.json` by `scripts/demo/hackathon-133/render-video.cjs`. 104.0 s, 1920x1080, 30 fps, no audio.
Source offsets are seconds into each raw capture; crops are w:h:x:y in source pixels, scaled to fill the 1920x1000 picture.

Filled values: pool block = 30941311 (mainnet 177, from the Sources panel); retail tx = 0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999, block 36521165;
seller got 0.000928 tUSDT vs DEX 0.000906 tUSDT (+2.4 %), buyer paid 0.000999 tUSDT vs DEX 0.001021 tUSDT (-2.2 %), after fees (from the 133 app's retail receipt card).
Institutional tx = 0xfecec824c813df00065ceca58ea2bde002dc21ffe5a144caf95de55ed05e38d4, block 36526290; institution wallet 0x060710F37Dc3EBD0755d43522828098524911Aa1: -10,000 test USD, +78,000 test HKD
(balanceOf at blocks 36526289 and 36526290, equal to `reports/dual-market/institution-book-133.json` walletDeltas).

| Time | Scene | Label | Source @ offset | What is on screen / edit | Subtitle |
|---|---|---|---|---|---|
| 0:00-0:04 | Retail home | Local mock engine | `local/home.png` | still of the retail home (Market tab) | OptiMarket matches opposite orders when that beats the DEX quote. |
| 0:04-0:08.1 | Order assistant: pool question | Local mock engine | `local/local.mp4` @ 3.43 s | typed question + Send | First I ask the order assistant how the WHSK pool is doing. |
| 0:08.1-0:09 | Order assistant: pool question | Local mock engine · model wait cut | `local/local.mp4` @ 21.28 s | answer arrives; 13.769 s of the 14.769 s model/tool wait cut before it | First I ask the order assistant how the WHSK pool is doing. |
| 0:09-0:16 | Order assistant: pool question | Local mock engine · model wait cut | `local/local.mp4` @ 22.15 s | answer, then Sources opened (chain 177, block) | It reads mainnet 177 at block 30941311, read-only. |
| 0:16-0:25 | Order assistant: draft and confirm | Local mock engine | `local/local.mp4` @ 30.10 s | typed request, draft card (no cut, reply took 2.462 s) | Then I ask it for a draft: sell 1,000 WHSK, minimum 0.08. |
| 0:25-0:33.2 | Order assistant: draft and confirm | Local mock engine | `local/local.mp4` @ 39.10 s | Final order form conditions opened, Confirm, form shows 0.08 | Confirming only fills in the form. No order is placed. |
| 0:33.2-0:40.7 | Small order: no better route | Local mock engine | `local/local.mp4` @ 49.31 s | quantity 10, Get quote -> 0 USDT savings, Original route estimate 100% DEX | At 10 WHSK, no match beats the DEX, so nothing settles. |
| 0:40.7-0:44.7 | Operator script on testnet 133 | Testnet 133 | `terminal/terminal.mp4` @ 0.00 s | command and its recorded output, shown whole from the first frame (no typing) | Testnet only: test tokens and keys; our operator script sends settlement. |
| 0:44.7-0:50.4 | Operator script on testnet 133 | Testnet 133 | `terminal/terminal.mp4` @ 3.91 s | settlementTx / receiptStatus / block / route highlighted | This 0.012 WHSK match settled: status 1, block 36521165. |
| 0:50.4-0:54.7 | Retail receipt in the 133 app | Testnet 133 | `testnet/card.mp4` @ 0.30 s crop 1536:800:360:4 | receipt card (cropped, centred), pointer on the tx link | The app shows the same transaction. |
| 0:54.7-0:59.4 | Retail receipt in the 133 app | Testnet 133 | `testnet/card.mp4` @ 6.32 s crop 1536:800:360:4 | pointer on the seller row | After fees, the seller got 2.4% more than the DEX quote. |
| 0:59.4-1:03.6 | Retail receipt in the 133 app | Testnet 133 | `testnet/card.mp4` @ 13.18 s crop 1536:800:360:4 | pointer on the buyer row | And the buyer paid 2.2% less. |
| 1:03.6-1:05.3 | HashKey testnet explorer | Testnet 133 | `testnet/card.mp4` @ 28.38 s crop 1536:800:360:4 | click on the card's tx link | The HashKey testnet explorer shows Success, in the same block. |
| 1:05.3-1:07.2 | HashKey testnet explorer | Testnet 133 | `testnet/explorer-v2.mp4` @ 0.20 s crop 1760:916:150:44 | explorer tx page: Status Success, Block (page-load wait cut; recorded zoom left out) | The HashKey testnet explorer shows Success, in the same block. |
| 1:07.2-1:12.7 | HashKey testnet explorer | Testnet 133 | `testnet/explorer-v2.mp4` @ 6.10 s crop 1760:916:150:44 | Token transfers tab opened: WHSK and tUSDT rows | Token transfers: WHSK and tUSDT change hands in one transaction. |
| 1:12.7-1:16.3 | Institutional order in the app | Local app · institutional book | `institution/institution-book.mp4` @ 2.42 s crop 1488:775:216:0 | order book shows the resting bid (Buy 10,000 USD @ 7.80) | On the institutional side, a bid rests: 10,000 USD at 7.80 HKD. |
| 1:16.3-1:20.2 | Institutional order in the app | Local app · institutional book | `institution/institution-book.mp4` @ 6.10 s crop 1488:775:216:0 | Sell selected, 10,000 and 7.79 typed, Place order | A second institution sells 10,000 USD with a 7.79 limit. |
| 1:20.2-1:24 | Institutional order in the app | Local app · institutional book | `institution/institution-book.mp4` @ 9.91 s crop 1488:775:216:0 | Your orders: Sell 10000 USD Matched; order assistant: FILLED | It fills at the bid's 7.80. The app shows Matched. |
| 1:24-1:30.5 | Settled on chain 133 | Testnet 133 | `institution/institution-chain.mp4` @ 0.00 s | left: app at Matched / FILLED; right: explorer tx page, Success, block 36526290 | Settled on chain 133: Success, block 36526290. |
| 1:30.5-1:36 | Settled on chain 133 | Testnet 133 | `institution/institution-chain.mp4` @ 6.50 s | right: balanceOf the institution wallet at blocks 36526289 and 36526290 (-10,000 test USD, +78,000 test HKD) | The institution's wallet: 10,000 test USD out, 78,000 test HKD in. |
| 1:36-1:39.6 | Closing | Testnet 133 | `terminal/closing.png` | closing card (still): both settlement txs | On HashKey testnet 133, two trades settled on chain: |
| 1:39.6-1:44 | Closing | Testnet 133 | `terminal/closing.png` | closing card (still) | a retail match, and an institutional order from the app. |
