// Builds the 120-second manifest for render-video.cjs from the capture markers, following
// outputs/데모_시나리오_v3.md (time, chain label, English subtitle with real values filled in).
// Usage: node scripts/demo/hackathon-133/timeline-133.cjs CAPTURE_DIR OUTPUT_DIR
const assert = require("node:assert/strict");
const { existsSync, readFileSync, writeFileSync, mkdirSync } = require("node:fs");
const { join, resolve } = require("node:path");

const capture = resolve(process.argv[2] || ".runtime/optimarket-133");
const output = resolve(process.argv[3] || "reports/optimarket-demo-133");
const read = (name) => JSON.parse(readFileSync(join(capture, name), "utf8"));
const local = read("local/local-evidence.json");
const terminal = read("terminal/terminal-evidence.json");
const testnet = read("testnet/testnet-evidence.json");
const L = local.markers, T = terminal.markers, C = testnet.markers;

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
assert.equal(testnet.card.settlementTx, tx);
assert.equal(testnet.explorer.statusText, "Success");
assert.equal(String(testnet.explorer.blockText), String(terminal.block));
assert(testnet.card.blockStatusRoute.startsWith(terminal.block + " / Success"));
const hash8 = tx.slice(0, 10);
const A = testnet.card.seller.got;
const B = testnet.card.seller.dexBenchmark.replace(/^would receive /, "");
const Cc = testnet.card.buyer.gave;
const D = testnet.card.buyer.dexBenchmark.replace(/^would pay /, "");

const LOCAL = local.engineStatus.mode === "FORK" ? "Local fork 31337" : "Local mock engine";
const TESTNET = "Testnet 133";
const r = (n) => Math.round(n * 1000) / 1000;
const shot = (path, start, duration, caption, tag, note) => {
  assert(existsSync(join(capture, path)), "Missing " + path);
  return { path, ...(start != null ? { start: r(Math.max(0, start)) } : {}), duration: r(duration), caption, tag, note };
};

const cap = {
  intro: "Two opposite orders trade with each other when that beats the DEX quote.",
  pool1: "I ask about the WHSK pool.",
  pool2: `Pool data from mainnet 177, block ${poolBlock}. Read-only. Model wait cut.`,
  draft1: "I ask for a draft: sell 1,000 WHSK, minimum 0.08.",
  draft2: "I confirm. Only the form changes. No order is registered.",
  noRoute: "I try a small order, 10 WHSK. No match beats the DEX after costs: quote only, nothing settles.",
  term1: "A separate 0.012 WHSK test order, settled earlier on testnet 133 by the operator script. Recorded output.",
  term2: `Status 1. Tx ${hash8}, block ${terminal.block}.`,
  card1: "The app shows the same tx.",
  card2: `Seller received 2.4% more than the DEX quote. Buyer paid 2.2% less. Both after fees.`,
  note: "Quote comparison on a tiny pool we seeded. It shows the mechanism, not the size of a real saving.",
  explorer: "Same tx on the HashKey testnet explorer: Success. WHSK and tUSDT move between the two wallets in one transaction.",
  institution: "An institutional order was also settled on 133 by script. Tx 0xb67ca269, Success.",
  closing: "One transaction on HashKey testnet 133: both sides beat the DEX quote. Settled by script, test token, pool seeded by us.",
};

const poolPrompt = L.poolPromptStart - 0.6;
const poolPromptLen = L.poolSent + 0.4 - poolPrompt;
const scenes = [
  { id: "home", title: "Retail home", shots: [
    shot("local/home.png", null, 5, cap.intro, LOCAL, "still of the retail home (Market tab)")] },
  { id: "pool", title: "Copilot pool question", shots: [
    shot("local/local.mp4", poolPrompt, poolPromptLen, cap.pool1, LOCAL, "typed question + Send"),
    shot("local/local.mp4", L.poolResponse - 0.6, 5 - poolPromptLen, cap.pool1, LOCAL,
      `answer arrives; ${r((L.poolResponse - 0.6) - (L.poolSent + 0.4))} s of the ${r(L.poolResponse - L.poolSent)} s model/tool wait cut before it`),
    shot("local/local.mp4", L.poolSources - 3.8, 8, cap.pool2, LOCAL, "answer, then Sources opened (chain 177, block)")] },
  { id: "draft", title: "Copilot draft and confirm", shots: [
    shot("local/local.mp4", L.draftPromptStart - 0.6, 9, cap.draft1, LOCAL, "typed request, draft card (no cut, reply took " + r(L.draftResponse - L.draftSent) + " s)"),
    shot("local/local.mp4", L.draftPromptStart + 8.4, 9, cap.draft2, LOCAL, "Final order form conditions opened, Confirm, form shows 0.08")] },
  { id: "no-route", title: "Trade result without a better route", shots: [
    shot("local/local.mp4", L.qtyEdit - 0.7, 8, cap.noRoute, LOCAL, "quantity 10, Get quote -> 0 USDT savings, Original route estimate 100% DEX")] },
  { id: "terminal", title: "Operator script on testnet 133", shots: [
    shot("terminal/terminal.mp4", 0, T.highlight - 0.3, cap.term1, TESTNET, "replayed command + recorded output"),
    shot("terminal/terminal.mp4", T.highlight - 0.3, 18 - (T.highlight - 0.3), cap.term2, TESTNET, "settlementTx / receiptStatus / block / route highlighted")] },
  { id: "receipt", title: "Retail testnet receipt in the 133 app", shots: [
    shot("testnet/card.mp4", 0, 6, cap.card1, TESTNET, "card, pointer on the tx link"),
    shot("testnet/card.mp4", 6, 14, cap.card2, TESTNET, "seller row, buyer row")] },
  { id: "note", title: "Receipt note", shots: [
    shot("testnet/card.mp4", 20, 8, cap.note, TESTNET, "card note paragraph")] },
  { id: "explorer", title: "HashKey testnet explorer", shots: [
    shot("testnet/card.mp4", C.linkGlide - 0.3, 1.7, cap.explorer, TESTNET, "click on the card's tx link"),
    shot("testnet/explorer-v2.mp4", 0, 12.3, cap.explorer, TESTNET, "explorer tab (page-load wait cut), zoom on Status / Block")] },
  { id: "institution", title: "Institutional testnet receipt", shots: [
    shot("testnet/institution.mp4", 0.2, 8, cap.institution, TESTNET, "scroll to the institutional receipt card")] },
  { id: "closing", title: "Closing", shots: [
    shot("terminal/closing.png", null, 8, cap.closing, TESTNET, "closing card (still)")] },
];

const scenario = [5, 13, 18, 8, 18, 20, 8, 14, 8, 8];
scenes.forEach((scene, i) => {
  const total = scene.shots.reduce((s, x) => s + x.duration, 0);
  assert(Math.abs(total - scenario[i]) < 0.01, `${scene.id} lasts ${total}, expected ${scenario[i]}`);
});
const manifest = { brand: "OptiMarket", fullViewport: true, expectedSeconds: 120, filename: "OptiMarket-Demo-133.mp4",
  scenes: scenes.map(({ id, title, shots }) => ({ id, title, tag: shots[0].tag,
    shots: shots.map(({ note, ...rest }) => rest) })) };
writeFileSync(join(capture, "timeline.json"), JSON.stringify(manifest, null, 2) + "\n");

const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}${s % 1 ? "." + String(Math.round((s % 1) * 10)) : ""}`;
let now = 0;
const rows = [];
for (const scene of scenes) for (const s of scene.shots) {
  rows.push(`| ${clock(now)}-${clock(now + s.duration)} | ${scene.title} | ${s.tag} | \`${s.path}\`${s.start != null ? ` @ ${s.start.toFixed(2)} s` : ""} | ${s.note} | ${s.caption} |`);
  now += s.duration;
}
mkdirSync(output, { recursive: true });
writeFileSync(join(output, "Timeline.md"), `# OptiMarket demo 133 — timeline

Rendered from \`capture/timeline.json\` by \`scripts/demo/hackathon-133/render-video.cjs\`. 120.0 s, 1920x1080, 30 fps.
Scenario: \`outputs/데모_시나리오_v3.md\` (120-second table). Source offsets are seconds into each raw capture.

Filled values: pool block {N} = ${poolBlock} (mainnet 177, from the Copilot Sources panel); {hash8} = ${hash8};
block = ${terminal.block}; {A} = ${A}, {B} = ${B}, {C} = ${Cc}, {D} = ${D} (from the 133 app's retail receipt card).

| Time | Scene | Label | Source @ offset | What is on screen / edit | Subtitle |
|---|---|---|---|---|---|
${rows.join("\n")}
`);
console.log(JSON.stringify({ poolBlock, hash8, A, B, C: Cc, D, label: LOCAL, total: now }));
