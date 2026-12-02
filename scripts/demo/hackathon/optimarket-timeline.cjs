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
const { case4, case5, case6 } = institution;

assert.equal(retail.cases.length, 3);
assert.deepEqual(retail.failures, []);
assert.equal(retail.chainId, 31337);
assert.equal(case4.status, "FILLED");
assert(case4.sellerNetMicroUSDT > case4.alternativeNetMicroUSDT);
assert.equal(case5.status, "PENDING");
assert.equal(case6.status, "FILLED");
assert.equal(case5.orderFingerprint, case6.orderFingerprint);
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

const fmt = (value, digits = 6) => Number(value).toLocaleString("en-US", { maximumFractionDigits: digits });
const usdt = (value) => fmt(value) + " USDT";
const micro = (value) => usdt(Number(value) / 1e6);
const gain = (value) => "+" + usdt(value);
const retailTag = "RETAIL  /  ANVIL FORK 31337";
const instTag = "INSTITUTIONAL  /  SYNTHETIC PRIVATE ORDERS  /  MOCK LEDGER";
const mainnet = "LIVE READS  /  HASHKEY CHAIN MAINNET 177";
const tradeCrop = [1048, 810, 12, 28];
const ticketCrop = [562, 574, 35, 166];
const settingsCrop = [562, 460, 35, 422];
const draftCrop = [374, 460, 1028, 238];
const instCrop = [1112, 670, 14, 218];
const withPath = (group, file, duration, caption, extra = {}) => {
  const path = join(group, file);
  assert(existsSync(join(capture, path)), "Missing capture " + path);
  return { path, duration, caption, ...extra };
};

const pick = (result, matcher) => {
  const pair = Object.entries(result.facts ?? {}).find(([label]) => matcher.test(label));
  assert(pair, "Missing " + matcher + " in " + result.tool);
  return pair[1];
};
const resultOf = (turn, tool) => {
  const result = turn.results.find((item) => item.tool === tool);
  assert(result && result.state === "AVAILABLE", "Unavailable capture result: " + tool);
  return result;
};
const sourceText = (turn, tool) => {
  const toolSource = turn.results.find((result) => result.tool === tool)?.source;
  const source = toolSource ?? turn.sources.find((item) => Number(item.chainId) === 177);
  assert(source && Number(source.chainId) === 177 && source.block && source.observedAt);
  return fmt(source.block, 0) + " · " + new Date(Number(source.observedAt) * 1000).toISOString().slice(11, 19) + " UTC";
};

function still(turn, marker, duration, caption, extra = {}) {
  const frame = turn.frames[marker];
  assert(frame, "Chat frame missing: " + marker);
  return withPath(chatFolder, frame.focus ?? frame.file, duration, caption, extra);
}
function motion(turn, marker, offset, duration, caption, extra = {}) {
  assert(Number.isFinite(turn.markers[marker]), "Chat marker missing: " + marker);
  const region = turn.frames.question?.clip;
  const crop = region && region.x >= 0 && region.y >= 0 && region.x + region.width <= 1440 && region.y + region.height <= 900
    ? [region.width, region.height, region.x, region.y].map((value) => Math.floor(value / 2) * 2)
    : null;
  return withPath(chatFolder, turn.video, duration, caption, {
    start: Math.max(0, turn.markers[marker] + offset), ...(crop ? { crop } : {}), ...extra,
  });
}

const overview = resultOf(chat.overview, "get_pool_state");
const activity = resultOf(chat.overview, "get_pool_activity");
const quote = resultOf(chat.quote, "get_price_impact");
const overviewProof = [
  ["Spot price", pick(overview, /^Spot price$/i)],
  ["Pool fee / active liquidity", pick(overview, /^Pool fee$/i) + " · " + pick(overview, /^Active liquidity/i) + " L"],
  ["24-hour swaps / turnover", pick(activity, /^Swaps$/i) + " · " + pick(activity, /^Total turnover$/i)],
  ["Observed block / time", sourceText(chat.overview, "get_pool_state")],
];
const quoteProof = [
  ["Indicative sell", "1,000 WHSK"],
  ["Estimated receive", pick(quote, /estimated receive/i)],
  ["Average execution price", pick(quote, /average price/i)],
  ["Impact excluding pool fee", pick(quote, /impact excl/i)],
  ["Estimated L2 gas", pick(quote, /estimated L2 gas/i)],
];
const choices = chat.draft.markers;
assert(choices.chooseStart < choices.chooseQuantity && choices.chooseQuantity < choices.choosePrice &&
  choices.choosePrice < choices.confirmClick && choices.confirmClick < choices.applied, "Missing ordered draft actions");
const draftStart = choices.chooseStart - 0.2;
const draftDuration = Math.ceil((choices.applied - draftStart + 0.55) * 10) / 10;
const draftResultDuration = Number((10 - draftDuration).toFixed(1));
assert(draftResultDuration >= 2, "Draft selection must leave time to inspect the updated form");
const scenes = [{
  id: "intro",
  title: "OptiMarket",
  tag: "HASHKEY CHAIN HACKATHON DEMO",
  proofTitle: "One workspace",
  proof: [["Retail", "Direct matching + HSKSwap"], ["Institutional", "Private conditional orders"], ["Copilot", "Live market data and trade preparation"]],
  shots: [withPath("intro", "intro.mp4", 4, "One Agent. Two Markets. Optimal Execution.")],
}, {
  id: "copilot",
  title: "Ask. Analyze. Simulate. Trade.",
  tag: mainnet,
  shots: [
    motion(chat.overview, "tool", -0.45, 2.1, "I ask about the WHSK pool before I trade.", {
      proofTitle: "Qwen3 requests live tools",
      proof: [["Pool", "Verified contract state"], ["Activity", "Actual swap logs"], ["Quote", "HSKSwap Quoter"]],
      events: ["Recorded tool calls · wait shortened"],
    }),
    still(chat.overview, "pool", 2.9, "I check the pool price and recent swaps.", {
      proofTitle: "Mainnet observation", proof: overviewProof,
    }),
    motion(chat.quote, "send", -1.05, 2, "What would I get for selling 1,000 WHSK?", {
      proofTitle: "Read-only simulation", proof: [["Request", "Sell 1,000 WHSK"], ["Source", "HashKey Mainnet · HSKSwap Quoter"]],
      events: ["Mainnet quote · wait shortened"],
    }),
    still(chat.quote, "quote", 3, "I review estimated proceeds, price impact and gas.", {
      proofTitle: "Mainnet trade estimate", proof: quoteProof,
    }),
    motion(chat.draft, "chooseStart", -0.2, draftDuration, "I choose which changes to keep and confirm them.", {
      crop: draftCrop, tag: retailTag, proofTitle: "Review the draft",
      proof: [["Current → proposed quantity", "750 → 1,000 WHSK"], ["Current → proposed minimum", "0.079 → 0.08 USDT / WHSK"]],
    }),
    withPath(chatFolder, chat.draft.frames.applied.file, draftResultDuration, "I check both values in my order form.", {
      crop: ticketCrop, tag: retailTag, proofTitle: "Order form updated",
      proof: [["Quantity", "1,000 WHSK"], ["Limit price", "0.08 USDT / WHSK"], ["Order submissions from chat", "0"]],
    }),
  ],
}];

const retailNames = [
  "Full direct settlement",
  "Direct settlement + HSKSwap",
  "Price and service fee optimization",
];
const inputDurations = [6.8, 6, 7];

for (const [index, row] of retail.cases.entries()) {
  const selected = row.selected;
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
  const fee = row.receipt.participants.reduce((sum, p) => sum + Number(p.serviceFeeUSDT), 0);

  const routeProof = priceCase ? [
    ["Signed price range", row.sellerFloor + "–" + row.buyerCeiling + " USDT / WHSK"],
    ["Simple midpoint", row.midpointUSDTperWHSK.toFixed(9) + " USDT / WHSK"],
    ["Optimized price", row.priceUSDTperWHSK.toFixed(9) + " USDT / WHSK"],
    ["Cost floor + target profit", micro(row.receipt.configuredOperatorCostMicroUSDT) + " + " + micro(row.receipt.configuredOperatorProfitMicroUSDT)],
    ["Charged service fee", usdt(fee)],
  ] : [
    ["Direct leg", fmt(direct) + " WHSK"],
    ["HSKSwap leg", fmt(selected.dexWHSK) + " WHSK"],
    ["Seller DEX benchmark (gross)", usdt(seller.dexBenchmarkGrossUSDT)],
    ["Buyer DEX benchmark (gross)", usdt(buyer.dexBenchmarkGrossUSDT)],
  ];
  const finalProof = [
    ...(priceCase ? [["Optimized price", row.priceUSDTperWHSK.toFixed(9) + " USDT / WHSK"]] :
      [[hybrid ? "Atomic split" : "Direct settlement", hybrid ? "600 direct + 400 DEX" : "1,000 WHSK"]]),
    ["Charged service fee", usdt(fee)],
    ["Buyer / seller estimated savings", gain(buyer.estimatedNetSavingsUSDT) + " / " + gain(seller.estimatedNetSavingsUSDT)],
    ["Combined estimated net savings", gain(selected.totalEstimatedSavingsUSDT)],
  ];
  const { markers } = row;
  const at = (name) => markers[name].atSeconds;
  const inputDuration = inputDurations[index];
  const inputEnd = at("humanEnd") - 0.04;
  const inputStart = inputEnd - inputDuration;
  assert(inputStart <= at("sellChoice") && inputEnd - at("priceEntered") >= 0.8 &&
    at("priceTyping") - at("priceFocused") >= 0.4, "Keep the full selection, entry and review for " + row.id);
  const inputCaption = priceCase ? "For this trade, I enter a higher minimum price." : "I select Sell and type my minimum price.";
  const routeCaption = priceCase ? "I check the execution price against both signed limits." : hybrid ?
    "I leave HSKSwap enabled to fill the remainder." : "I review the direct route and place the order.";
  const resultCaption = priceCase ? "Both traders meet their signed savings requirements." : hybrid ?
    "600 WHSK settle directly and 400 through HSKSwap in one transaction." :
    "My 1,000 WHSK order fills directly.";
  const shots = [withPath("retail", row.video, inputDuration, inputCaption, {
    start: inputStart, crop: ticketCrop, proofTitle: "Enter the sell order",
    proof: [["Standing buy", fmt(row.buyerQuantity) + " WHSK"], ["Sell quantity", "1,000 WHSK"]],
  })];
  if (hybrid) {
    shots.push(withPath("retail", row.video, 1.3, routeCaption, {
      start: at("dexChoice") - 0.2, crop: settingsCrop, proofTitle: "Review execution settings",
      proof: [["Available through direct matching", "600 WHSK"], ["Remaining", "400 WHSK"]],
    }));
  }
  shots.push(withPath("retail", markers.quote.filename, hybrid ? 1.6 : 2, routeCaption, {
    proofTitle: priceCase ? "Price and service fee" : "Read-only route comparison", proof: routeProof,
  }));
  if (index === 0) {
    assert(at("orderClick") - at("beforeOrder") >= 0.8);
    shots.push(withPath("retail", row.video, 1.7, routeCaption, {
      start: at("beforeOrder") - 0.12, crop: ticketCrop, proofTitle: "Place the order",
      proof: [["Quantity", "1,000 WHSK"], ["Minimum price", row.sellerFloor + " USDT / WHSK"]],
    }));
  }
  shots.push(withPath("retail", markers.confirmed.filename, [3.5, 3.1, 3][index], resultCaption, {
    crop: tradeCrop, proofTitle: "Confirmed fork receipt", proof: finalProof,
    events: ["Receipt status 1 · block " + fmt(row.receipt.blockNumber, 0),
      ...(priceCase ? ["MCP fee recovery · covered"] : [])],
  }));
  scenes.push({ id: row.id, title: retailNames[index], tag: retailTag, shots });
}

const case4Start = Math.max(0, (case4.timestamps?.encryptedOrderAccepted ?? 1) - 0.8);
scenes.push({
  id: "institution-immediate", title: "Private institutional matching", tag: instTag,
  shots: [
    withPath("institution", "case4.mp4", 3.5, "The institution submits a sealed order to the private ledger.", {
      start: case4Start, proofTitle: "Authorized private order",
      proof: [["Encrypted submission", "Sealed ciphertext"], ["Signature + constraints", "Verified on registration"],
        ["Cross-account lookup", "HTTP " + institution.unauthorizedRead]],
    }),
    withPath("institution", "case4.png", 7.5, "Two approved counterparties beat the single-party route and fill the order.", {
      crop: instCrop, proofTitle: "FILLED · 100,000 WHSK lots",
      proof: case4.route.map((leg) => [leg.participant, fmt(leg.lots, 0) + " WHSK lots"]).concat([
        ["Selected net proceeds", micro(case4.sellerNetMicroUSDT)], ["Single-party alternative", micro(case4.alternativeNetMicroUSDT)],
        ["Net improvement", gain(Number(case4.gainVsSingleMicroUSDT) / 1e6)],
      ]),
      events: ["Synthetic private ledger"],
    }),
  ],
}, {
  id: "institution-auto", title: "Pending orders re-optimize automatically", tag: instTag,
  shots: [
    withPath("institution", "case5.png", 4.5, "The order waits. Only 40 of the required 100 lots qualify.", {
      crop: instCrop, proofTitle: "PENDING",
      proof: [["Required quantity", fmt(case5.remainingLots, 0) + " WETH lots"], ["Authorized quantity", fmt(case5.eligibleLots, 0) + " WETH lots"],
        ["Order fingerprint", case5.orderFingerprint], ["Reason", "All-or-none conditions unmet"]],
    }),
    withPath("institution", "case6.mp4", 3, "A new compatible order triggers re-optimization.", {
      start: Math.max(0, case6.timestamps.authorizedArrival - 0.75), crop: instCrop,
      proofTitle: "An authorized order arrives", proof: [["New compatible liquidity", fmt(case6.addedLots, 0) + " WETH lots"],
        ["Existing order fingerprint", case6.orderFingerprint]], events: ["Engine re-evaluates existing order"],
    }),
    withPath("institution", "case6.png", 5.5, "The same order fills automatically under its signed conditions.", {
      crop: instCrop, proofTitle: "FILLED · Same order",
      proof: [["Order fingerprint", case6.orderFingerprint], ["Filled", fmt(case6.fillLots, 0) + " WETH lots"],
        ["Net proceeds", micro(case6.sellerNetMicroUSDT)], ["Manual settlement calls", String(institution.manualSettlements)]],
      events: ["Reconciled mock ledger"],
    }),
  ],
}, {
  id: "closing", title: "OptiMarket", tag: "HASHKEY CHAIN · HSKSWAP · QWEN3 · MCP",
  proofTitle: "Execution across both markets",
  proof: [["Real-time on-chain intelligence", "HashKey Chain + HSKSwap"],
    ["Intelligent execution optimization", "Qwen3 + exact route engine"],
    ["Private institutional matching", "Signed, sealed orders"],
    ["Automated settlement", "Local fork receipts + mock ledger"]],
  shots: [withPath("intro", "institution-home.png", 4, "Trade smarter. Disclose less. Execute efficiently.")],
});

const manifest = { brand: "OptiMarket", expectedSeconds: 90, filename: "OptiMarket-Demo.mp4", scenes };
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
assert(Math.abs(elapsed - 90) < 0.01);
writeFileSync(join(output, "Timeline.md"), "# OptiMarket · Final film timeline\n\n| Time | Scene | Key English caption |\n|---|---|---|\n" +
  table.join("\n") + "\n\nThe 90-second film includes English captions. English.srt contains the same caption timings.\n");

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
