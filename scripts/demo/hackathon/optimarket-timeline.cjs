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
assert.equal(chat.overview.conversationId, chat.quote.conversationId);
assert.equal(chat.quote.conversationId, chat.draft.conversationId);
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
    motion(chat.overview, "tool", -0.45, 2.6, "Real-time market intelligence powered by on-chain data.", {
      proofTitle: "Qwen3 requests live tools",
      proof: [["Pool", "Verified contract state"], ["Activity", "Actual swap logs"], ["Quote", "HSKSwap Quoter"]],
      events: ["Native tool calls · live stream", "Long waits shortened in the edit"],
    }),
    still(chat.overview, "pool", 4.6, "Pool state, swap activity and source block come from HashKey Chain.", {
      proofTitle: "Mainnet observation", proof: overviewProof,
    }),
    motion(chat.quote, "tool", -0.28, 2.4, "Ask what selling 1,000 WHSK would return.", {
      proofTitle: "Read-only simulation", proof: [["Request", "Sell 1,000 WHSK"], ["Source", "HashKey Mainnet · HSKSwap Quoter"]],
      events: ["Live tool progress", "Long waits shortened in the edit"],
    }),
    still(chat.quote, "quote", 3.6, "See estimated proceeds, price impact and network gas.", {
      proofTitle: "Mainnet trade estimate", proof: quoteProof,
    }),
    motion(chat.draft, "readyToApply", -0.35, 2.8, "Review and apply the proposed quantity and price.", {
      crop: undefined, tag: retailTag, proofTitle: "Order draft", proof: [["Sell quantity", "1,000 WHSK"], ["Minimum price", "0.08 USDT / WHSK"]],
      events: ["User confirms form changes"],
    }),
    withPath(chatFolder, chat.draft.frames.applied.file, 4, "The draft updates the form. The trader still reviews and signs.", {
      tag: retailTag, proofTitle: "Draft applied on the local fork",
      proof: [["Quantity", "1,000 WHSK"], ["Limit price", "0.08 USDT / WHSK"], ["Order submissions from chat", "0"]],
      events: ["Fork execution uses its own quotes"],
    }),
  ],
}];

const retailNames = [
  "Full direct settlement",
  "Direct settlement + HSKSwap",
  "Price and service fee optimization",
];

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

  const limits = [["Signed seller floor", row.sellerFloor + " USDT / WHSK"], ["Signed buyer ceiling", row.buyerCeiling + " USDT / WHSK"]];
  const inputProof = priceCase ? limits.concat([
    ["Simple midpoint", row.midpointUSDTperWHSK.toFixed(9) + " USDT / WHSK"],
  ]) : [["Standing buy", fmt(row.buyerQuantity) + " WHSK"], ["Incoming sell", "1,000 WHSK"]];
  const routeProof = priceCase ? [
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
  const captions = [
    priceCase ? "Signed price limits bound the optimizer's search." : hybrid ? "A 600 WHSK buy is available for a 1,000 WHSK sell." : "A signed 1,000 WHSK bid is ready to match.",
    priceCase ? "The engine selects a price and fee within signed constraints." : "The engine compares eligible routes with the fork's DEX benchmark.",
    priceCase ? "Both traders meet their signed savings requirements." : hybrid ?
      "600 WHSK settle directly and 400 through HSKSwap in one transaction." :
      "Compatible orders settle directly, reducing estimated costs.",
  ];
  scenes.push({ id: row.id, title: retailNames[index], tag: retailTag, shots: [
    withPath("retail", row.video, 3.2, captions[0], {
      start: Math.max(0, row.markers.buyer.atSeconds - 0.18), proofTitle: "Signed order conditions", proof: inputProof,
      events: ["Local test wallets · 31337"],
    }),
    withPath("retail", row.markers.quote.filename, 3.8, captions[1], {
      proofTitle: priceCase ? "Price and service fee" : "Read-only route comparison",
      proof: routeProof, events: [selected.kind + " selected"],
    }),
    withPath("retail", row.video, 5, captions[2], {
      start: row.markers.confirmed.atSeconds, crop: tradeCrop,
      proofTitle: "Confirmed fork receipt", proof: finalProof,
      events: ["Receipt status 1 · block " + fmt(row.receipt.blockNumber, 0),
        ...(priceCase ? ["MCP fee recovery · covered"] : [])],
    }),
  ]});
}

const case4Start = Math.max(0, (case4.timestamps?.encryptedOrderAccepted ?? 1) - 0.8);
scenes.push({
  id: "institution-immediate", title: "Private institutional matching", tag: instTag,
  shots: [
    withPath("institution", "case4.mp4", 4, "The institution submits a sealed order to the private ledger.", {
      start: case4Start, proofTitle: "Authorized private order",
      proof: [["Encrypted submission", "Sealed ciphertext"], ["Signature + constraints", "Verified on registration"],
        ["Cross-account lookup", "HTTP " + institution.unauthorizedRead]],
    }),
    withPath("institution", "case4.png", 8, "Two approved counterparties beat the single-party route and fill the order.", {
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
    withPath("institution", "case5.png", 5, "The order waits. Only 40 of the required 100 lots qualify.", {
      crop: instCrop, proofTitle: "PENDING",
      proof: [["Required quantity", fmt(case5.remainingLots, 0) + " WETH lots"], ["Authorized quantity", fmt(case5.eligibleLots, 0) + " WETH lots"],
        ["Order fingerprint", case5.orderFingerprint], ["Reason", "All-or-none conditions unmet"]],
    }),
    withPath("institution", "case6.mp4", 3.5, "A new compatible order triggers re-optimization.", {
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
