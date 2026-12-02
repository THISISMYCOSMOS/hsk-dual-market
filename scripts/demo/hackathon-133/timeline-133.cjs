// Builds the v3 manifest for render-video.cjs from the capture markers (time, chain label, English subtitle
// with real values filled in). v3: no typing animation, every app/explorer shot cropped so its content is
// centred, and the institutional scenes show the app order (Matched / FILLED) and its settlement on chain 133.
// Usage: node scripts/demo/hackathon-133/timeline-133.cjs CAPTURE_DIR OUTPUT_DIR
const assert = require("node:assert/strict");
const { existsSync, readFileSync, writeFileSync, mkdirSync } = require("node:fs");
const { join, resolve } = require("node:path");

const capture = resolve(process.argv[2] || ".runtime/optimarket-133");
const output = resolve(process.argv[3] || "reports/optimarket-demo-133");
const root = resolve(__dirname, "../../..");
const read = (name) => JSON.parse(readFileSync(join(capture, name), "utf8"));
const local = read("local/local-evidence.json");
const terminal = read("terminal/terminal-evidence.json");
const testnet = read("testnet/testnet-evidence.json");
const explorer2 = read("testnet/explorer-v2-evidence.json");
const book = read("institution/institution-timeline.json");
const chain = read("institution/institution-chain-evidence.json");
const inst = JSON.parse(readFileSync(join(root, "reports/dual-market/institution-book-133.json"), "utf8"));
const L = local.markers, T = terminal.markers, C = testnet.markers, E = explorer2.markers;

// Values filled in from what the screens show.
const mainnetSources = local.pool.sources.filter((s) => s.chainId === 177 && s.block);
assert(mainnetSources.length, "Pool answer needs a mainnet 177 source");
const poolBlock = mainnetSources[0].block;
assert(mainnetSources.every((s) => s.block === poolBlock));
assert(local.pool.sourcesText.includes(poolBlock), "Block must be on screen in Sources");
assert.deepEqual(local.draft.proposals, { side: "SELL", amount: "1000", price: "0.08" });
assert.equal(local.orderRegistrationRequestsDuringDraft, 0);
assert.equal(local.noRoute.total, 0);
assert.equal(local.noRoute.referenceOnly, true);
const tx = terminal.settlementTx;
assert.equal(tx, "0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999");
assert.equal(terminal.receiptStatus, 1);
assert.equal(terminal.block, 36521165);
assert.equal(testnet.card.settlementTx, tx);
assert.equal(testnet.explorer.statusText, "Success");
assert.equal(explorer2.status, "Success");
assert.equal(String(explorer2.block), String(terminal.block));
assert(explorer2.hasWHSK && explorer2.hasTUSDT, "Token transfers tab must list WHSK and tUSDT");
assert(testnet.card.blockStatusRoute.startsWith(terminal.block + " / Success"));
const A = testnet.card.seller.got;
const B = testnet.card.seller.dexBenchmark.replace(/^would receive /, "");
const Cc = testnet.card.buyer.gave;
const D = testnet.card.buyer.dexBenchmark.replace(/^would pay /, "");
// Subtitle percentages, after fees: seller 928 vs 906 -> +2.4 %, buyer 999 vs 1,021 -> -2.2 %.
const num = (x) => Number(x.replace(/ tUSDT$/, ""));
assert.equal(((num(A) / num(B) - 1) * 100).toFixed(1), "2.4");
assert.equal(((1 - num(Cc) / num(D)) * 100).toFixed(1), "2.2");

// Institutional order from the app, settled on chain 133.
const S = inst.settlement, W = S.institution;
assert.equal(book.quantity, "10000");
assert.deepEqual(book.resting, { side: "Buy", price: "7.80" });
assert.deepEqual(book.taker, { side: "Sell", price: "7.79" });
assert(/Sell 10000 USD Matched/.test(book.uiOrdersText), "app shows the sell order Matched");
assert.equal(inst.bookFill.side, "Sell");
assert.equal(inst.bookFill.quantityLots, 10000);
assert.equal(inst.bookFill.fillPriceMicroHKD, 7800000);
assert.equal(inst.bookFill.takerLimitMicroHKD, 7790000);
assert.equal(chain.tx, S.txHash);
assert.equal(chain.tx, "0xfecec824c813df00065ceca58ea2bde002dc21ffe5a144caf95de55ed05e38d4");
assert.equal(chain.block, S.block);
assert.equal(chain.block, 36526290);
assert.equal(chain.status, "Success");
assert.equal(chain.blockText, String(S.block));
assert.equal(chain.receiptStatus, 1);
assert.equal(chain.wallet, W);
assert.deepEqual(chain.balances.map((b) => b.delta), [-10000, 78000]);
assert.deepEqual(S.walletDeltas[W], [-10000, 78000 * 1e6]);
const step = (name) => {
  const after = book.steps.slice(book.steps.findIndex((s) => s.step === "recording started"));
  const found = after.find((s) => s.step.startsWith(name));
  assert(found, "missing book step " + name);
  return found.msSinceRecordingStart / 1000;
};
const K = { book: step("order book shows the resting bid"), sell: step("taker institution: Sell selected"),
  matched: step("UI shows the order Matched") };

const LOCAL = local.engineStatus.mode === "FORK" ? "Local fork 31337" : "Local mock engine";
const TESTNET = "Testnet 133";
const APP = "Local app · institutional book";
const r = (n) => Math.round(n * 1000) / 1000;
// opts: crop [w,h,x,y] in source pixels; hold: freeze the source frame at `start` (a still cut from the capture).
const shot = (path, start, duration, caption, tag, note, opts = {}) => {
  assert(existsSync(join(capture, path)), "Missing " + path);
  return { path, ...(start != null ? { start: r(Math.max(0, start)) } : {}), duration: r(duration),
    ...(opts.crop ? { crop: opts.crop } : {}), ...(opts.hold ? { hold: true } : {}), ...(opts.padColor ? { padColor: opts.padColor } : {}), caption, tag, note };
};
const span = (path, from, to, caption, tag, note, opts) => shot(path, from, to - from, caption, tag, note, opts);
// Crops (source pixels, w:h:x:y, all 1.92:1 so they fill the 1920x1000 picture without bars).
const CARD = [1536, 800, 360, 4];          // retail receipt card only: drops the empty sidebar and the next card
const EXPLORER = [1760, 916, 150, 44];     // explorer main column: drops the left icon rail and gas bar
const EXPLORER_TOP = [1760, 704, 150, 44];  // same columns as EXPLORER, cut above the recorded pointer (y ~760); padded with the page's white
const BOOK = [1488, 775, 216, 0];          // app box of the 1920x1080 institutional recording

// v3.1 subtitles (product name: HSK OptimalMarket; the recorded UI header still reads "HSK Dual-Market").
const cap = {
  problem: "Two opposite DEX swaps each pay the spread and price impact.",
  intro: "HSK OptimalMarket matches them when both beat the DEX quote.",
  pool1: "First I ask the AI Copilot about the WHSK pool.",
  pool2: `It only reads the live mainnet pool, here at block ${poolBlock}.`,
  draft1: "Then I ask it for a draft: sell 1,000 WHSK, minimum 0.08.",
  draft2: "Confirming only fills the form. The Copilot cannot sign or send.",
  noRoute: "At 10 WHSK no match beats the DEX: quote only, nothing settles.",
  scope: "Now a real testnet trade, sent by our script with test keys.",
  term: `This 0.012 WHSK match settled: status 1, block ${terminal.block}.`,
  quote: "The contract re-reads both DEX quotes; if one moved, it reverts.",
  seller: "After fees, the seller got 2.4% more than the DEX quote.",
  buyer: "And the buyer paid 2.2% less.",
  explorer1: "The public explorer agrees: Success, same block.",
  explorer2: "Token transfers: WHSK and tUSDT change hands in one transaction.",
  inst1: "One institution is already bidding: 10,000 USD at 7.80 HKD.",
  inst2: "A second institution sends a private sell: 10,000 USD, 7.79 limit.",
  inst3: "It fills at the bid's 7.80. The app shows Matched.",
  chain1: `Settled on chain 133 under its signed mandate: Success, block ${S.block}.`,
  chain2: "The institution's wallet: 10,000 test USD out, 78,000 test HKD in.",
  close1: "Two trades settled on HashKey testnet 133: retail and institutional.",
  close2: "Both are public. Check them on the explorer, read-only.",
};
for (const [key, line] of Object.entries(cap)) {
  assert(line.split(/\s+/).length <= 12, `${key} is too long`);
  assert(!/OptiMarket/.test(line), `${key} uses the old product name`);
}
assert(/EIP-712 mandate/.test(S.authorizedBy), "signed mandate claim needs the evidence file");

// Cut points are actions or results; synthetic pointer glides between targets are cut out (see notes).
const LM = "local/local.mp4", BK = "institution/institution-book.mp4", CH = "institution/institution-chain.mp4";
const glidePool = 3.4, poolAt = 3.8;               // pointer glides to the input 3.4-3.8 s, typing starts 4.03
const sourcesGlide = [23.4, 25.45];                // scroll + glide to the Sources toggle, cut
const draftAt = 30.55;                             // pointer reaches the input, typing starts 30.7
const draftWait = [L.draftSent + 0.23, L.draftResponse - 0.14]; // 2.1 s of the 2.46 s reply wait, cut
const conditionsClick = [L.conditionsClick - 0.3, L.conditionsClick + 0.2], atConfirm = L.confirmClick - 0.25; // panel opens under the parked pointer 41.7-45.0 s; cut
const qtyAt = 49.85;                               // pointer on the quantity field, edit at 50.0
const bookTab = K.book - 1.67, sellGlide = [K.book + 1.98, K.sell], matchedAt = K.matched - 0.06; // tab switched; book open until ~5.5 s; glide to Sell cut
const bookHold = K.book + 1.78, placeHold = K.matched - 0.6; // pointer resting on a control it clicks next
const scenes = [
  { id: "opening", title: "Problem and idea", shots: [
    shot("local/home.png", null, 3.3, cap.problem, LOCAL, "retail home, still"),
    span(LM, 0, glidePool, cap.intro, LOCAL, "retail home (recording start, before the pointer moves)")] },
  { id: "pool", title: "AI Copilot: pool question", shots: [
    span(LM, poolAt, L.poolSent + 0.4, cap.pool1, LOCAL, "question typed into the Copilot, Send"),
    span(LM, L.poolResponse - 0.6, L.poolAnswer + 0.05, cap.pool1, LOCAL,
      `answer arrives; ${r(L.poolResponse - 0.6 - (L.poolSent + 0.4))} s of the ${r(L.poolResponse - L.poolSent)} s model/tool wait cut`),
    span(LM, L.poolAnswer + 0.05, sourcesGlide[0], cap.pool2, LOCAL, "answer"),
    span(LM, sourcesGlide[1], L.poolSources + 2.4, cap.pool2, LOCAL, "Sources clicked: chain 177, block (scroll and pointer glide cut)")] },
  { id: "draft", title: "AI Copilot: draft and confirm", shots: [
    span(LM, draftAt, L.draftSend + 0.25, cap.draft1, LOCAL, "draft request typed, Send"),
    span(LM, draftWait[1], 40.6, cap.draft1, LOCAL, `draft card arrives (${r(draftWait[1] - draftWait[0])} s of the ${r(L.draftResponse - L.draftSent)} s reply wait cut)`),
    span(LM, conditionsClick[0], conditionsClick[1], cap.draft2, LOCAL, "Final order form conditions clicked"),
    shot(LM, atConfirm, 2.2, cap.draft2, LOCAL, "held frame: conditions open, pointer on Confirm selected changes (3.3 s with the pointer over the rows cut)", { hold: true }),
    span(LM, atConfirm, L.formShown + 0.65, cap.draft2, LOCAL, "Confirm clicked; the form's minimum price shows 0.08")] },
  { id: "no-route", title: "Small order: no better route", shots: [
    span(LM, qtyAt, L.noRouteResult + 3.9, cap.noRoute, LOCAL, "quantity 10, Get quote -> 0 USDT savings, 100% DEX, quote only")] },
  { id: "terminal", title: "Operator script on testnet 133", shots: [
    shot("terminal/terminal.mp4", 2.0, 4.4, cap.scope, TESTNET, "command and its recorded output (static page; held frame)", { hold: true }),
    span("terminal/terminal.mp4", T.highlight - 0.55, T.highlight + 5.1, cap.term, TESTNET, "settlementTx / receiptStatus / block / route highlighted")] },
  { id: "receipt", title: "Retail receipt in the 133 app", shots: [
    span("testnet/card.mp4", C.txHover + 0.1, C.seller - 0.75, cap.quote, TESTNET, "receipt card, pointer resting on the tx link it later clicks", { crop: CARD }),
    shot("testnet/card.mp4", C.seller - 0.8, 4.2, cap.seller, TESTNET, "same frame held (the recorded pointer then glides to the figures; left out)", { crop: CARD, hold: true }),
    shot("testnet/card.mp4", C.seller - 0.8, 3.0, cap.buyer, TESTNET, "same frame held", { crop: CARD, hold: true })] },
  { id: "explorer", title: "HashKey testnet explorer", shots: [
    shot("testnet/explorer-v2.mp4", 1.0, 3.2, cap.explorer1, TESTNET, "explorer tx page, static crop on hash / Status Success / Block (no zoom; pointer outside the crop)", { crop: EXPLORER_TOP, hold: true, padColor: "0xffffff" }),
    span("testnet/explorer-v2.mp4", E.tabClick - 0.03, E.tabClick + 4.6, cap.explorer2, TESTNET, "Token transfers tab clicked; WHSK and tUSDT rows load", { crop: EXPLORER })] },
  { id: "institution-app", title: "Institutional order in the app", shots: [
    span(BK, bookTab, bookHold, cap.inst1, APP, "Institutional tab, USD / HKD, order book: Best bid 7.8 / 10000", { crop: BOOK }),
    shot(BK, bookHold, 0.9, cap.inst1, APP, "held frame: order book open, pointer on the Order book toggle", { crop: BOOK, hold: true }),
    span(BK, sellGlide[1], placeHold, cap.inst2, APP, "Sell clicked, 10,000 and 7.79 typed (glide to Sell cut)", { crop: BOOK }),
    shot(BK, placeHold, 0.6, cap.inst2, APP, "held frame: pointer on Place order", { crop: BOOK, hold: true }),
    span(BK, placeHold, matchedAt, cap.inst2, APP, "Place order clicked", { crop: BOOK }),
    span(BK, matchedAt, matchedAt + 5.0, cap.inst3, APP, "Your orders: Sell 10000 USD Matched; order assistant: FILLED", { crop: BOOK })] },
  { id: "institution-chain", title: "Settled on chain 133", shots: [
    span(CH, chain.markers.explorerStart, chain.markers.panelStart, cap.chain1, TESTNET,
      "left: app at Matched / FILLED; right: explorer tx page (still from before the pointer glide), Success, block " + S.block),
    span(CH, chain.markers.panelStart, chain.markers.end, cap.chain2, TESTNET,
      "right: balanceOf the institution wallet at blocks " + (S.block - 1) + " and " + S.block + " (-10,000 test USD, +78,000 test HKD)")] },
  { id: "closing", title: "Closing", shots: [
    shot("terminal/closing.png", null, 3.8, cap.close1, TESTNET, "plain closing card: both settlement txs and the repo URL"),
    shot("terminal/closing.png", null, 4.2, cap.close2, TESTNET, "closing card")] },
];
for (const scene of scenes) for (const s of scene.shots) assert(s.duration > 0.3, `${scene.id}: shot too short`);

const total = r(scenes.reduce((sum, scene) => sum + scene.shots.reduce((s, x) => s + x.duration, 0), 0));
assert(total > 85 && total <= 120, "running time " + total);
const manifest = { brand: "HSK OptimalMarket", fullViewport: true, cornerLabels: false, expectedSeconds: total, filename: "OptiMarket-Demo-133.mp4",
  scenes: scenes.map(({ id, title, shots }) => ({ id, title, tag: shots[0].tag,
    shots: shots.map(({ note, ...rest }) => rest) })) };
writeFileSync(join(capture, "timeline.json"), JSON.stringify(manifest, null, 2) + "\n");

const clock = (s) => { const t = Math.round(s * 10) / 10; const m = Math.floor(t / 60), sec = (t - m * 60).toFixed(1).replace(/\.0$/, "");
  return `${m}:${sec.padStart(sec.includes(".") ? 4 : 2, "0")}`; };
let now = 0;
const rows = [];
for (const scene of scenes) for (const s of scene.shots) {
  rows.push(`| ${clock(now)}-${clock(now + s.duration)} | ${scene.title} | ${s.tag} | \`${s.path}\`${s.start != null ? ` @ ${s.start.toFixed(2)} s` : ""}${s.crop ? ` crop ${s.crop.join(":")}` : ""}${s.hold ? " (held frame)" : ""} | ${s.note} | ${s.caption} |`);
  now += s.duration;
}
mkdirSync(output, { recursive: true });
writeFileSync(join(output, "Timeline.md"), `# HSK OptimalMarket demo 133 — timeline

**v3.1 (2026-12-03):** same captures as v3, no new recording. Subtitles revised (problem first, Copilot limits, quote
re-check, signed mandate, verifiable close; product name HSK OptimalMarket); no corner badges in the subtitle band; synthetic
pointer glides cut out and no pointer parked on figures (held frames instead); explorer shown as a plain static crop;
plain closing card; cuts placed on clicks and results; the Copilot section is shorter and the institutional scenes longer.
The "Environment" column below is documentation only; it is not drawn on screen. Earlier renders are kept as
\`OptiMarket-Demo-133-v3.mp4\`, \`-v2.mp4\` and \`-v1.mp4\`.

Rendered from \`capture/timeline.json\` by \`scripts/demo/hackathon-133/render-video.cjs\`. ${total.toFixed(1)} s, 1920x1080, 30 fps, no audio.
Source offsets are seconds into each raw capture; crops are w:h:x:y in source pixels, scaled to fill the 1920x1000 picture.

Filled values: pool block = ${poolBlock} (mainnet 177, from the Sources panel); retail tx = ${tx}, block ${terminal.block};
seller got ${A} vs DEX ${B} (+2.4 %), buyer paid ${Cc} vs DEX ${D} (-2.2 %), after fees (from the 133 app's retail receipt card).
Institutional tx = ${S.txHash}, block ${S.block}; institution wallet ${W}: -10,000 test USD, +78,000 test HKD
(balanceOf at blocks ${S.block - 1} and ${S.block}, equal to \`reports/dual-market/institution-book-133.json\` walletDeltas).

| Time | Scene | Environment | Source @ offset | What is on screen / edit | Subtitle |
|---|---|---|---|---|---|
${rows.join("\n")}
`);
console.log(JSON.stringify({ poolBlock, tx, A, B, C: Cc, D, label: LOCAL, total: now }));
