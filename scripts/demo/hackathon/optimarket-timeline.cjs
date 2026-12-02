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
const orders = institution.localOrders;

assert.equal(retail.cases.length, 3);
assert.deepEqual(retail.failures, []);
assert.equal(retail.chainId, 31337);
assert.equal(orders.length, 3);
assert.deepEqual(orders.map((order) => order.case), ["immediate", "pending", "pending-to-filled"]);
assert.equal(new Set(orders.map((order) => order.orderFingerprint)).size, 3);
assert(orders.every((order) => order.market === orders[0].market));
const [immediate, pending, transitioning] = orders;
assert.equal(immediate.before.status, "FILLED");
assert.equal(immediate.visibleInitialStatus, "Matched");
assert.equal(pending.before.status, "OPEN");
assert.equal(pending.after.status, "OPEN");
assert.equal(pending.afterOtherFill.status, "OPEN");
assert.equal(transitioning.before.status, "OPEN");
for (const order of [pending, transitioning]) {
  assert.equal(order.before.remainingQuantity, order.quantity);
  assert.equal(order.before.filledQuantity, "0");
  assert.equal(order.visibleInitialStatus, "Pending");
}
assert.equal(pending.afterOtherFill.remainingQuantity, pending.quantity);
for (const order of [immediate, transitioning]) {
  assert.equal(order.after.status, "FILLED");
  assert.equal(order.after.filledQuantity, order.quantity);
  assert.equal(order.after.remainingQuantity, "0");
  assert.equal(order.after.fills.length, 1);
  assert.equal(order.visibleFilledStatus, "Matched");
}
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
const retailTag = "RETAIL · ANVIL FORK 31337";
const mainnet = "HASHKEY CHAIN MAINNET 177 · LIVE MARKET DATA · WAIT EDITED";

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

function chatPrompt(turn, caption, extra) {
  const { promptStart, typing, question, send, sent } = turn.markers;
  assert(promptStart < typing && typing < question && question < send && send < sent,
    "Show the empty input, typed question and click on Send");
  assert(!/\b(?:english|language)\b/i.test(turn.question), "Use a direct trading question");
  const offset = -0.08;
  const start = Math.max(0, promptStart + offset);
  const duration = Math.ceil((sent - start + 0.15) * 10) / 10;
  return chatMotion(turn, "promptStart", offset, duration, caption, extra);
}

function liveResult(turn, tool) {
  const result = turn.results.find((item) => item.tool === tool);
  assert(result?.state === "AVAILABLE" && result.source?.chainId === 177 && result.source?.block,
    "Missing mainnet result for " + tool);
  return result;
}

const pool = liveResult(chat.overview, "get_pool_state");
const activity = liveResult(chat.overview, "get_pool_activity");
const quote = liveResult(chat.quote, "get_price_impact");
const poolPrice = Number(pool.facts["Spot price"].split(" ")[0].replaceAll(",", ""));
assert(Number.isFinite(poolPrice) && poolPrice > 0);
const poolPriceDisplay = poolPrice.toLocaleString("en-US", { maximumSignificantDigits: 3 });
const buyCount = activity.facts["WHSK buys"];
const sellCount = activity.facts["WHSK sells"];
assert(buyCount != null && sellCount != null && activity.facts["Analysis window"]);
const estimatedReceive = Object.entries(quote.facts).find(([label]) => /estimated receive/i.test(label))?.[1];
assert(estimatedReceive);
const quoteAmount = Number(estimatedReceive.split(" ")[0].replaceAll(",", ""));
assert(Number.isFinite(quoteAmount));
for (const turn of [chat.overview, chat.quote, chat.draft]) {
  assert(typeof turn.answer === "string" && turn.answer.trim() && !/[가-힣]/.test(turn.answer),
    "Every Copilot answer in the film must be in English");
}

const draft = chat.draft.markers;
const draftOffset = -0.3;
const draftStart = draft.chooseStart + draftOffset;
const draftDuration = Math.ceil((draft.applied - draftStart + 0.2) * 10) / 10;
const appliedDuration = 1.6;
assert(draft.chooseStart < draft.chooseQuantity && draft.chooseQuantity < draft.choosePrice &&
  draft.choosePrice < draft.confirmClick && draft.confirmClick < draft.applied,
  "Show each draft choice and confirmation");

const marketPrompt = chatPrompt(chat.overview, "I type a question about the WHSK pool.");
const quotePrompt = chatPrompt(chat.quote, "I ask what I would get for selling 1,000 WHSK.");
const draftPrompt = chatPrompt(chat.draft, "I ask the Copilot to prepare an order.", { tag: retailTag });
const replyTime = 26 - marketPrompt.duration - quotePrompt.duration - draftPrompt.duration - draftDuration - appliedDuration;
const marketHold = Number((replyTime * 0.55).toFixed(1));
const quoteHold = Number((replyTime - marketHold).toFixed(1));
assert(marketHold >= 3.9 && quoteHold >= 3.1, "Leave enough time to read both market replies");

const scenes = [{
  id: "intro", title: "OptiMarket", tag: "HASHKEY CHAIN HACKATHON DEMO",
  shots: [shot("intro", "intro.mp4", 4, "OptiMarket brings retail and institutional orders into one workspace.")],
}, {
  id: "copilot", title: "Check the market and draft an order", tag: mainnet,
  shots: [
    marketPrompt,
    chatStill(chat.overview, "answer", marketHold, "1 WHSK is about " + poolPriceDisplay + " USDT. " +
      buyCount + " buys and " + sellCount + " sells over the last " + activity.facts["Analysis window"] + "."),
    quotePrompt,
    chatStill(chat.quote, "answer", quoteHold,
      "I could receive about " + quoteAmount.toLocaleString("en-US", { maximumFractionDigits: 2 }) +
      " USDT before network fees."),
    draftPrompt,
    chatMotion(chat.draft, "chooseStart", draftOffset, draftDuration,
      "I review the quantity and minimum price, then confirm.", { tag: retailTag }),
    chatStill(chat.draft, "applied", appliedDuration,
      "The draft is applied. I can place the order when ready.", { tag: retailTag }),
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

const localBookTag = "INSTITUTIONAL · LOCAL HSK / USD ORDER BOOK";
const institutionCases = [
  { title: "Institutional order 1 fills immediately", duration: 11,
    caption: "A buyer is already offering $" + Number(immediate.after.fills[0].price).toFixed(2) + ". All " + immediate.quantity + " HSK fill immediately." },
  { title: "Institutional order 2 stays pending", duration: 11,
    caption: "No seller meets my $" + pending.limitPrice + " limit. The order stays Pending." },
  { title: "Institutional order 3 fills after waiting", duration: 13 },
];

for (const [index, order] of orders.entries()) {
  const outcome = institutionCases[index];
  const t = order.timestamps;
  const start = Math.max(0, t.entryStart - 0.2);
  const inputDuration = Math.ceil((Math.max(t.placeClick + 0.35, t.accepted + 0.25) - start) * 10) / 10;
  assert(t.entryStart < t.sideSelected && t.sideSelected < t.quantityEntered &&
    t.quantityEntered < t.priceTyping && t.priceTyping < t.priceEntered &&
    t.placeClick - t.priceEntered >= 0.55 && t.placeClick < t.accepted,
    "Show selection, quantity, price and submission for " + order.case);
  const tag = localBookTag + " · ORDER " + (index + 1);
  const inputCaption = order.side === "Buy" ?
    "I choose Buy, type the quantity and maximum price, then click Place order." :
    "I choose Sell, type the quantity and minimum price, then click Place order.";
  const shots = [shot("institution", order.video, inputDuration, inputCaption, { start })];
  if (order.case === "pending-to-filled") {
    const transitionStart = Number((start + inputDuration).toFixed(3));
    const transitionDuration = Math.ceil((t.filledVisible - transitionStart + 0.45) * 10) / 10;
    const filledDuration = Number((outcome.duration - inputDuration - transitionDuration).toFixed(1));
    assert(t.accepted < transitionStart && transitionStart < t.peerArrival &&
      t.peerArrival < t.filledVisible && filledDuration >= 2,
      "Allow time to see the same order change from Pending to Matched");
    shots.push(
      shot("institution", order.video, transitionDuration,
        "The order waits until a buyer meets the $" + order.limitPrice + " minimum.", { start: transitionStart }),
      shot("institution", order.frames.filled, filledDuration, "The same order fills automatically. Order 2 is still Pending.", { tag: tag + " · FILLED" }),
    );
  } else {
    const resultDuration = Number((outcome.duration - inputDuration).toFixed(1));
    assert(resultDuration >= 2, "Leave time to read the result for " + order.case);
    shots.push(shot("institution", order.frames.accepted, resultDuration, outcome.caption,
      { tag: tag + (order.before.status === "FILLED" ? " · FILLED" : " · PENDING") }));
  }
  scenes.push({ id: "institution-" + order.case, title: outcome.title, tag, shots });
}

scenes.push({
  id: "closing", title: "OptiMarket", tag: "HASHKEY CHAIN · HSKSWAP · QWEN3 · MCP",
  shots: [shot("intro", "institution-home.png", 4, "OptiMarket for retail and institutional trading.")],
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
