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
const shot = (path, start, duration, caption, tag, note, crop) => {
  assert(existsSync(join(capture, path)), "Missing " + path);
  return { path, ...(start != null ? { start: r(Math.max(0, start)) } : {}), duration: r(duration), ...(crop ? { crop } : {}), caption, tag, note };
};
// Crops (source pixels, w:h:x:y, all 1.92:1 so they fill the 1920x1000 picture without bars).
const CARD = [1536, 800, 360, 4];      // retail receipt card only: drops the empty sidebar and the next card
const EXPLORER = [1760, 916, 150, 44]; // explorer main column: drops the left icon rail and gas bar
const BOOK = [1488, 775, 216, 0];       // app box of the 1920x1080 institutional recording

const cap = {
  intro: "OptiMarket matches opposite orders when that beats the DEX quote.",
  pool1: "First I ask the order assistant how the WHSK pool is doing.",
  pool2: `It reads mainnet 177 at block ${poolBlock}, read-only.`,
  draft1: "Then I ask it for a draft: sell 1,000 WHSK, minimum 0.08.",
  draft2: "Confirming only fills in the form. No order is placed.",
  noRoute: "At 10 WHSK, no match beats the DEX, so nothing settles.",
  scope: "Testnet only: test tokens and keys; our operator script sends settlement.",
  term: `This 0.012 WHSK match settled: status 1, block ${terminal.block}.`,
  card1: "The app shows the same transaction.",
  seller: "After fees, the seller got 2.4% more than the DEX quote.",
  buyer: "And the buyer paid 2.2% less.",
  explorer1: "The HashKey testnet explorer shows Success, in the same block.",
  explorer2: "Token transfers: WHSK and tUSDT change hands in one transaction.",
  inst1: "On the institutional side, a bid rests: 10,000 USD at 7.80 HKD.",
  inst2: "A second institution sells 10,000 USD with a 7.79 limit.",
  inst3: "It fills at the bid's 7.80. The app shows Matched.",
  chain1: `Settled on chain 133: Success, block ${S.block}.`,
  chain2: "The institution's wallet: 10,000 test USD out, 78,000 test HKD in.",
  close1: "On HashKey testnet 133, two trades settled on chain:",
  close2: "a retail match, and an institutional order from the app.",
};
for (const [key, line] of Object.entries(cap)) assert(line.split(/\s+/).length <= 13, `${key} is too long`);

const poolPrompt = L.poolPromptStart - 0.6;
const poolPromptLen = L.poolSent + 0.4 - poolPrompt;
const WAIT = LOCAL + " · model wait cut";
const bookStart = K.book - 1.1, sellAt = K.sell - 0.1, matchedAt = K.matched - 0.2;
const scenes = [
  { id: "home", title: "Retail home", shots: [
    shot("local/home.png", null, 4, cap.intro, LOCAL, "still of the retail home (Market tab)")] },
  { id: "pool", title: "Order assistant: pool question", shots: [
    shot("local/local.mp4", poolPrompt, poolPromptLen, cap.pool1, LOCAL, "typed question + Send"),
    shot("local/local.mp4", L.poolResponse - 0.6, 5 - poolPromptLen, cap.pool1, WAIT,
      `answer arrives; ${r((L.poolResponse - 0.6) - (L.poolSent + 0.4))} s of the ${r(L.poolResponse - L.poolSent)} s model/tool wait cut before it`),
    shot("local/local.mp4", L.poolSources - 3.8, 7, cap.pool2, WAIT, "answer, then Sources opened (chain 177, block)")] },
  { id: "draft", title: "Order assistant: draft and confirm", shots: [
    shot("local/local.mp4", L.draftPromptStart - 0.6, 9, cap.draft1, LOCAL, "typed request, draft card (no cut, reply took " + r(L.draftResponse - L.draftSent) + " s)"),
    shot("local/local.mp4", L.draftPromptStart + 8.4, L.formShown + 1 - (L.draftPromptStart + 8.4), cap.draft2, LOCAL, "Final order form conditions opened, Confirm, form shows 0.08")] },
  { id: "no-route", title: "Small order: no better route", shots: [
    shot("local/local.mp4", L.qtyEdit - 0.7, 7.5, cap.noRoute, LOCAL, "quantity 10, Get quote -> 0 USDT savings, Original route estimate 100% DEX")] },
  { id: "terminal", title: "Operator script on testnet 133", shots: [
    shot("terminal/terminal.mp4", 0, T.highlight - 0.5, cap.scope, TESTNET, "command and its recorded output, shown whole from the first frame (no typing)"),
    shot("terminal/terminal.mp4", T.highlight - 0.5, 5.7, cap.term, TESTNET, "settlementTx / receiptStatus / block / route highlighted")] },
  { id: "receipt", title: "Retail receipt in the 133 app", shots: [
    shot("testnet/card.mp4", 0.3, 4.3, cap.card1, TESTNET, "receipt card (cropped, centred), pointer on the tx link", CARD),
    shot("testnet/card.mp4", C.seller - 0.5, 4.7, cap.seller, TESTNET, "pointer on the seller row", CARD),
    shot("testnet/card.mp4", C.buyer - 0.5, 4.2, cap.buyer, TESTNET, "pointer on the buyer row", CARD)] },
  { id: "explorer", title: "HashKey testnet explorer", shots: [
    shot("testnet/card.mp4", C.linkGlide - 0.3, 1.7, cap.explorer1, TESTNET, "click on the card's tx link", CARD),
    shot("testnet/explorer-v2.mp4", 0.2, E.zoomStart - 0.25, cap.explorer1, TESTNET, "explorer tx page: Status Success, Block (page-load wait cut; recorded zoom left out)", EXPLORER),
    shot("testnet/explorer-v2.mp4", E.zoomEnd + 0.4, 5.5, cap.explorer2, TESTNET, "Token transfers tab opened: WHSK and tUSDT rows", EXPLORER)] },
  { id: "institution-app", title: "Institutional order in the app", shots: [
    shot("institution/institution-book.mp4", bookStart, sellAt - bookStart, cap.inst1, APP, "order book shows the resting bid (Buy 10,000 USD @ 7.80)", BOOK),
    shot("institution/institution-book.mp4", sellAt, matchedAt - sellAt, cap.inst2, APP, "Sell selected, 10,000 and 7.79 typed, Place order", BOOK),
    shot("institution/institution-book.mp4", matchedAt, 3.8, cap.inst3, APP, "Your orders: Sell 10000 USD Matched; order assistant: FILLED", BOOK)] },
  { id: "institution-chain", title: "Settled on chain 133", shots: [
    shot("institution/institution-chain.mp4", chain.markers.explorerStart, chain.markers.panelStart - chain.markers.explorerStart, cap.chain1, TESTNET,
      "left: app at Matched / FILLED; right: explorer tx page, Success, block " + S.block),
    shot("institution/institution-chain.mp4", chain.markers.panelStart, chain.markers.end - chain.markers.panelStart, cap.chain2, TESTNET,
      "right: balanceOf the institution wallet at blocks " + (S.block - 1) + " and " + S.block + " (-10,000 test USD, +78,000 test HKD)")] },
  { id: "closing", title: "Closing", shots: [
    shot("terminal/closing.png", null, 3.6, cap.close1, TESTNET, "closing card (still): both settlement txs"),
    shot("terminal/closing.png", null, 4.4, cap.close2, TESTNET, "closing card (still)")] },
];

const total = r(scenes.reduce((sum, scene) => sum + scene.shots.reduce((s, x) => s + x.duration, 0), 0));
assert(total > 95 && total <= 120, "running time " + total);
const manifest = { brand: "OptiMarket", fullViewport: true, expectedSeconds: total, filename: "OptiMarket-Demo-133.mp4",
  scenes: scenes.map(({ id, title, shots }) => ({ id, title, tag: shots[0].tag,
    shots: shots.map(({ note, ...rest }) => rest) })) };
writeFileSync(join(capture, "timeline.json"), JSON.stringify(manifest, null, 2) + "\n");

const clock = (s) => { const t = Math.round(s * 10) / 10; const m = Math.floor(t / 60), sec = (t - m * 60).toFixed(1).replace(/\.0$/, "");
  return `${m}:${sec.padStart(sec.includes(".") ? 4 : 2, "0")}`; };
let now = 0;
const rows = [];
for (const scene of scenes) for (const s of scene.shots) {
  rows.push(`| ${clock(now)}-${clock(now + s.duration)} | ${scene.title} | ${s.tag} | \`${s.path}\`${s.start != null ? ` @ ${s.start.toFixed(2)} s` : ""}${s.crop ? ` crop ${s.crop.join(":")}` : ""} | ${s.note} | ${s.caption} |`);
  now += s.duration;
}
mkdirSync(output, { recursive: true });
writeFileSync(join(output, "Timeline.md"), `# OptiMarket demo 133 — timeline

**v3 (2026-12-03):** institutional scenes rebuilt (order placed and matched in the app, then its settlement on chain 133
with the institution wallet's balance change); terminal scene shortened with no typing animation; receipt, explorer and
app shots cropped so their content is centred; subtitles rewritten as short spoken lines with one scope line. v2 is kept as
\`OptiMarket-Demo-133-v2.mp4\`, v1 as \`OptiMarket-Demo-133-v1.mp4\`.

Rendered from \`capture/timeline.json\` by \`scripts/demo/hackathon-133/render-video.cjs\`. ${total.toFixed(1)} s, 1920x1080, 30 fps, no audio.
Source offsets are seconds into each raw capture; crops are w:h:x:y in source pixels, scaled to fill the 1920x1000 picture.

Filled values: pool block = ${poolBlock} (mainnet 177, from the Sources panel); retail tx = ${tx}, block ${terminal.block};
seller got ${A} vs DEX ${B} (+2.4 %), buyer paid ${Cc} vs DEX ${D} (-2.2 %), after fees (from the 133 app's retail receipt card).
Institutional tx = ${S.txHash}, block ${S.block}; institution wallet ${W}: -10,000 test USD, +78,000 test HKD
(balanceOf at blocks ${S.block - 1} and ${S.block}, equal to \`reports/dual-market/institution-book-133.json\` walletDeltas).

| Time | Scene | Label | Source @ offset | What is on screen / edit | Subtitle |
|---|---|---|---|---|---|
${rows.join("\n")}
`);
console.log(JSON.stringify({ poolBlock, tx, A, B, C: Cc, D, label: LOCAL, total: now }));
