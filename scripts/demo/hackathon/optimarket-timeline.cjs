const assert = require("node:assert/strict");
const { existsSync, mkdirSync, readFileSync, writeFileSync } = require("node:fs");
const { join, resolve } = require("node:path");

const capture = resolve(process.argv[2] || ".runtime/optimarket-capture");
const output = resolve(process.argv[3] || "reports/optimarket-demo");
const read = (name) => JSON.parse(readFileSync(join(capture, name), "utf8"));
const retail = read("retail/evidence.json");
const institution = read("institution/evidence.json");
const chatFolder = "chat";
const chat = read(join(chatFolder, "chat-evidence.json"));
const mcp = read("mcp-proof.json");
const trace = readFileSync(join(capture, "retail/engine-trace.jsonl"), "utf8").trim().split("\n").map(JSON.parse);
const { localOrder, case4, case5, case6 } = institution;

assert.equal(retail.cases.length, 3);
assert.deepEqual(retail.failures, []);
assert.equal(retail.chainId, 31337);
assert.equal(localOrder.before.status, "OPEN");
assert.equal(localOrder.after.status, "FILLED");
assert.equal(localOrder.before.remainingQuantity, localOrder.quantity);
assert.equal(localOrder.after.filledQuantity, localOrder.quantity);
assert.equal(localOrder.after.remainingQuantity, "0");
assert.equal(localOrder.after.fills.length, 1);
assert.equal(localOrder.browserEncryptedPosts, 2);
assert.equal(localOrder.visibleFilledStatus, "Matched");
assert.equal(case4.status, "FILLED");
assert(case4.sellerNetMicroUSDT > case4.alternativeNetMicroUSDT);
assert.equal(case5.status, "PENDING");
assert.equal(case6.status, "FILLED");
assert.equal(case5.orderFingerprint, case6.orderFingerprint);
assert.match(case5.orderFingerprint, /^[0-9a-f]{10}$/);
assert(case5.eligibleLots < case5.remainingLots);
assert.equal(case5.eligibleLots + case6.addedLots, case6.fillLots);
assert.equal(case5.remainingLots, case6.fillLots);
assert.equal(case6.remainingLots, 0);
assert.equal(institution.manualSettlements, 0);
assert.equal(institution.externalRequests, 0);
assert.equal(institution.unauthorizedRead, "404");
assert.equal(mcp.result.covered, true);
assert(chat.overview.modelTools?.includes("get_pool_state") || chat.overview.modelTools?.includes("get_pool_activity"));
assert(chat.quote.modelTools?.includes("get_price_impact"));
assert.match(chat.overview.conversationFingerprint, /^[0-9a-f]+$/);
assert.equal(chat.overview.conversationFingerprint, chat.quote.conversationFingerprint);
assert.equal(chat.quote.conversationFingerprint, chat.draft.conversationFingerprint);
assert.equal(chat.orderForm.orderRegistrationRequests, 0);
assert.equal(chat.orderForm.after.quantity.replaceAll(",", ""), "1000");
assert.equal(chat.orderForm.after.minimumPrice, "0.08");

const fmt = (value) => Number(value).toLocaleString("en-US", { maximumFractionDigits: 6 });
const usdt = (value) => fmt(value) + " USDT";
const micro = (value) => usdt(Number(value) / 1e6);
const retailTag = "RETAIL · ANVIL FORK 31337";
const instTag = "INSTITUTIONAL · SYNTHETIC ORDERS · MOCK LEDGER";
const mainnet = "HASHKEY CHAIN MAINNET 177 · READ ONLY · WAIT EDITED";

function shot(group, file, duration, caption, extra = {}) {
  const path = join(group, file);
  assert(existsSync(join(capture, path)), "Missing capture " + path);
  return { path, duration, caption, ...extra };
}

function chatStill(turn, marker, duration, caption, extra) {
  const frame = turn.frames[marker];
  assert(frame?.file, "Missing Copilot frame " + marker);
  return shot(chatFolder, frame.file, duration, caption, extra);
}

function chatMotion(turn, marker, offset, duration, caption, extra) {
  assert(Number.isFinite(turn.markers[marker]), "Missing Copilot marker " + marker);
  return shot(chatFolder, turn.video, duration, caption,
    { start: Math.max(0, turn.markers[marker] + offset), ...extra });
}

function liveResult(turn, tool) {
  const result = turn.results.find((item) => item.tool === tool);
  assert(result?.state === "AVAILABLE" && result.source?.chainId === 177 && result.source?.block,
    "Missing mainnet result for " + tool);
  return result;
}

liveResult(chat.overview, "get_pool_state");
liveResult(chat.overview, "get_pool_activity");
const quote = liveResult(chat.quote, "get_price_impact");
const estimatedReceive = Object.entries(quote.facts).find(([label]) => /estimated receive/i.test(label))?.[1];
assert(estimatedReceive);

const draft = chat.draft.markers;
const draftOffset = -0.8;
const draftDuration = 9.5;
assert(draft.chooseStart < draft.chooseQuantity && draft.chooseQuantity < draft.choosePrice &&
  draft.choosePrice < draft.confirmClick && draft.confirmClick < draft.applied &&
  draft.chooseStart + draftOffset + draftDuration >= draft.applied + 0.8, "Show each draft choice and confirmation");

const poolCaption = "I check the spot price, recent swaps and source block.";
const scenes = [{
  id: "intro", title: "OptiMarket", tag: "HASHKEY CHAIN HACKATHON DEMO",
  shots: [shot("intro", "intro.mp4", 5, "OptiMarket brings retail and institutional orders into one workspace.")],
}, {
  id: "copilot", title: "Ask, analyze and prepare an order", tag: mainnet,
  shots: [
    chatMotion(chat.overview, "typing", 0, 5, "I ask the Copilot about the WHSK pool."),
    chatMotion(chat.overview, "tool", -0.2, 1.5, "Qwen3 looks up live HashKey Chain data."),
    chatStill(chat.overview, "pool", 2.5, poolCaption),
    chatMotion(chat.overview, "sources", -1.1, 2, poolCaption),
    chatMotion(chat.quote, "typing", 0, 4, "What would I get for selling 1,000 WHSK?"),
    chatStill(chat.quote, "quote", 4, "HSKSwap estimates " + estimatedReceive + " before network gas."),
    chatMotion(chat.draft, "chooseStart", draftOffset, draftDuration,
      "I review the draft, select the quantity and limit price, and confirm my choices.", { tag: retailTag }),
    chatStill(chat.draft, "applied", 3.5, "I check the updated order form. It now shows 1,000 WHSK and a 0.08 USDT minimum.", { tag: retailTag }),
  ],
}];

const retailCuts = [
  { title: "Full direct settlement", input: 7, review: 5.8, receipt: 5.2 },
  { title: "Direct settlement + HSKSwap", input: 7, review: 5.2, receipt: 4.8 },
  { title: "Price and service fee optimization", input: 7.4, review: 5, receipt: 3.6 },
];

for (const [index, row] of retail.cases.entries()) {
  const { selected, markers } = row;
  const seller = selected.sides.find((part) => part.role === "seller");
  const buyer = selected.sides.find((part) => part.role === "buyer");
  assert(Number(seller.estimatedNetSavingsUSDT) > 0 && Number(buyer.estimatedNetSavingsUSDT) > 0);
  assert.equal(row.receipt.status, 1);
  assert(trace.some((event) => event.event === "TRANSACTION_CONFIRMED" && event.tx_hash === row.receipt.transactionHash));
  const hybrid = index === 1;
  const priceCase = index === 2;
  assert.equal(selected.kind, hybrid ? "HYBRID_MATCH" : "DIRECT_MATCH");
  const direct = selected.legs.reduce((sum, leg) => sum + Number(leg.whsk), 0);
  assert.equal(direct, hybrid ? 600 : 1000);
  assert.equal(Number(selected.dexWHSK), hybrid ? 400 : 0);
  const fee = row.receipt.participants.reduce((sum, part) => sum + Number(part.serviceFeeUSDT), 0);

  const cut = retailCuts[index];
  const at = (name) => markers[name].atSeconds;
  const start = Math.max(0, Math.floor((at("marketSelected") - 0.8) * 10) / 10);
  const reviewStart = Number((start + cut.input).toFixed(1));
  assert(start <= at("sellChoice") && reviewStart - at("priceEntered") >= 0.8 &&
    at("priceTyping") - at("priceFocused") >= 0.4, "Show the full price entry for " + row.id);
  assert(reviewStart + cut.review > at("orderClick") + 0.2, "Show Order click for " + row.id);

  const inputCaption = priceCase ? "I choose Sell and enter a higher minimum for this order." :
    "I switch to Market, choose Sell and type my minimum price.";
  const reviewCaption = priceCase ? "My floor is " + row.sellerFloor + " and the buyer's ceiling is " + row.buyerCeiling + " USDT per WHSK. I place the order." :
    hybrid ? "I leave HSKSwap enabled to fill the remainder and place the order." :
    "I review the direct route and place the order.";
  const receiptCaption = priceCase ? "The engine selects " + row.priceUSDTperWHSK.toFixed(9) +
    " vs. the " + fmt(row.midpointUSDTperWHSK) + " midpoint. The service fee is " + usdt(fee) + "." :
    hybrid ? "600 WHSK fill directly and 400 through HSKSwap in one transaction." :
    "All 1,000 WHSK fill directly. The estimated combined net savings are " + usdt(selected.totalEstimatedSavingsUSDT) + ".";
  scenes.push({ id: row.id, title: cut.title, tag: retailTag, shots: [
    shot("retail", row.video, cut.input, inputCaption, { start }),
    shot("retail", row.video, cut.review, reviewCaption, { start: reviewStart }),
    shot("retail", row.video, cut.receipt, receiptCaption, { start: at("confirmed") + 1.35 }),
  ] });
}

const entry = localOrder.timestamps;
const entryStart = Math.max(0, entry.entryStart - 0.2);
const entryDuration = Math.ceil((entry.placeClick - entryStart + 0.45) * 10) / 10;
const localPendingDuration = 2;
const localMatchedDuration = Number((13 - entryDuration - localPendingDuration).toFixed(1));
assert(entry.entryStart < entry.sellSelected && entry.sellSelected < entry.quantityEntered &&
  entry.quantityEntered < entry.priceTyping && entry.priceTyping < entry.priceEntered &&
  entry.placeClick - entry.priceEntered >= 0.65 && entry.placeClick < entry.accepted &&
  entry.accepted < entry.peerArrival && entry.peerArrival < entry.filledVisible &&
  localMatchedDuration >= 1.5, "Show the whole institutional order entry and both order states");
const localBookTag = "INSTITUTIONAL · LOCAL ORDER BOOK · " + localOrder.market.toUpperCase();
const localFill = localOrder.after.fills[0];
const demoOrderTag = "INSTITUTIONAL · PRIVATE MOCK LEDGER · DEMO ORDER " + case5.orderFingerprint.toUpperCase();
scenes.push({
  id: "institution-entry", title: "Place an institutional limit order", tag: localBookTag,
  shots: [
    shot("institution", localOrder.video, entryDuration,
      "I choose Sell, enter the quantity and minimum price, then click Place order.", { start: entryStart }),
    shot("institution", localOrder.frames.accepted, localPendingDuration, "My order is now Pending in the local book."),
    shot("institution", localOrder.frames.filled, localMatchedDuration,
      "A buy order arrives. All " + localFill.quantity + " HSK match at $" + Number(localFill.price).toFixed(2) + " each."),
  ],
}, {
  id: "institution-immediate", title: "Private institutional matching", tag: instTag,
  shots: [
    shot("institution", "case4.png", 3, "Two approved counterparties fill 60,000 + 40,000 WHSK.", {
      tag: instTag + " · " + micro(case4.gainVsSingleMicroUSDT) + " MORE THAN SINGLE ROUTE",
    }),
  ],
}, {
  id: "institution-auto", title: "Pending orders re-optimize automatically", tag: instTag,
  shots: [
    shot("institution", "case5.png", 4,
      "All " + fmt(case5.remainingLots) + " WETH lots must fill together. Only " + fmt(case5.eligibleLots) + " qualify.",
      { tag: demoOrderTag + " · PENDING" }),
    shot("institution", "case6.mp4", 3,
      "An approved buyer adds the missing " + fmt(case6.addedLots) + " lots.",
      { start: Math.max(0, case6.timestamps.authorizedArrival - 0.9), tag: demoOrderTag }),
    shot("institution", "case6.png", 4,
      "All " + fmt(case6.fillLots) + " WETH lots fill automatically, with no manual settlement.",
      { tag: demoOrderTag + " · FILLED" }),
  ],
}, {
  id: "closing", title: "OptiMarket", tag: "HASHKEY CHAIN · HSKSWAP · QWEN3 · MCP",
  shots: [shot("intro", "institution-home.png", 5, "OptiMarket for retail and institutional trading.")],
});

const manifest = { brand: "OptiMarket", fullViewport: true, expectedSeconds: 120, filename: "OptiMarket-Demo.mp4", scenes };
const write = (file, value) => writeFileSync(file, JSON.stringify(value, null, 2) + "\n");
mkdirSync(output, { recursive: true });
write(join(capture, "timeline.json"), manifest);

const formatTime = (value) => {
  const pad = (num) => String(num).padStart(2, "0");
  return pad(Math.floor(value / 60)) + ":" + pad(Math.floor(value % 60));
};
let elapsed = 0;
const table = scenes.map((scene) => {
  const start = elapsed;
  elapsed += scene.shots.reduce((sum, shot) => sum + shot.duration, 0);
  return "| " + formatTime(start) + "–" + formatTime(elapsed + 0.001) + " | " + scene.title + " | " +
    scene.shots.at(-1).caption + " |";
});
assert(Math.abs(elapsed - manifest.expectedSeconds) < 0.01);
writeFileSync(join(output, "Timeline.md"), "# OptiMarket · Final film timeline\n\n| Time | Scene | Key English caption |\n|---|---|---|\n" +
  table.join("\n") + "\n\nThe two-minute film shows the full browser viewport. English.srt contains the same timings as the captions below the app.\n");

const safeChatTurn = ({ conversationId, ...turn }) => turn;
const evidence = {
  retail,
  institutional: institution,
  copilot: {
    captureFolder: chatFolder, sameConversation: true,
    overview: safeChatTurn(chat.overview), quote: safeChatTurn(chat.quote), draft: safeChatTurn(chat.draft),
    orderForm: chat.orderForm,
  },
  mcp,
};
write(join(output, "Scenario-Evidence.json"), evidence);
writeFileSync(join(output, "Retail-Engine-Trace.jsonl"), trace.filter((event) =>
  ["OPTIMAL_ROUTE_SELECTED", "TRANSACTION_CONFIRMED"].includes(event.event))
  .map((event) => JSON.stringify(event)).join("\n") + "\n");
