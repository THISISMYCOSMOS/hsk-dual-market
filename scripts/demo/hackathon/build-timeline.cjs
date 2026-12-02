const assert = require("node:assert/strict");
const { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } = require("node:fs");
const { join, resolve } = require("node:path");

const capture = resolve(process.argv[2] || "/private/tmp/hsk-hackathon");
const output = resolve(process.argv[3] || "reports/hackathon-demo");
const read = (path) => JSON.parse(readFileSync(join(capture, path), "utf8"));
const retail = read("retail/evidence.json");
const inst = read("institution/evidence.json");
const ai = read("ai/live-local-review.json");
const trace = join(capture, "retail", "engine-trace.jsonl");
const observed = readFileSync(trace, "utf8").trim().split("\n").map((line) => JSON.parse(line));
const { case4, case5, case6 } = inst;
assert.equal(retail.cases.length, 3);
assert.deepEqual(retail.failures, []);
assert.equal(retail.chainId, 31337);
assert.equal(case4.status, "FILLED");
assert.equal(case5.status, "PENDING");
assert.equal(case6.status, "FILLED");
assert.equal(case5.orderFingerprint, case6.orderFingerprint);
assert.equal(inst.manualSettlements, 0);
assert.equal(inst.externalRequests, 0);

const usdt = (value, precision = 6) => Number(value).toFixed(precision).replace(/0+$/, "").replace(/\.$/, "") + " USDT";
const micro = (value) => usdt(Number(value) / 1e6);
const lots = (value) => Number(value).toLocaleString("en-US");
const signed = (value) => "+" + usdt(value);
const retailTag = "RETAIL  /  HASHKEY MAINNET FORK  /  LOCAL";
const instTag = "INSTITUTIONAL  /  SYNTHETIC ORDERS  /  MOCK LEDGER";
const retailCrop = [1184, 806, 128, 24];
const orderCrop = [1104, 690, 168, 210];
const withPath = (group, name, duration, caption, extra = {}) => ({
  path: join(group, name), duration, caption,
  ...(group === "retail" ? { crop: retailCrop } : group === "institution" ? { crop: orderCrop } : {}),
  ...extra,
});
const readOnly = (market) => {
  const record = ai[market].provider;
  if (!record.llmCalls) return ["Model API unavailable"];
  const tool = record.tools.map((item) => item.name).filter(Boolean);
  return ["/agent/review · synthetic local orders", "Qwen3 · " + record.llmCalls + " API calls · read-only",
    ...([...new Set(tool)].length ? [...new Set(tool)].map((name) => "Tool · " + name) : ["Model returned no tool calls"])];
};

const scenes = [{
  id: "intro", title: "Better execution within signed limits", tag: "HACKATHON SUBMISSION",
  proofTitle: "Two markets, one workspace",
  proof: [["Retail", "Direct matching + HSKSwap"], ["Institutional", "Encrypted conditional orders"], ["Verification", "Local fork receipts + model API"]],
  shots: [withPath("intro", "intro.mp4", 5,
    "HSK Dual-Market optimizes retail and institutional execution within signed limits.")],
}];

const retailCaptions = [
  ["A 1,000 WHSK bid is already signed.", "The engine compares the DEX-only benchmark with a full direct match.",
    "Both traders save. The full order settles on the local fork."],
  ["A 1,000 WHSK ask crosses a 600 WHSK bid.", "The engine compares the hybrid route with the full DEX quote.",
    "600 WHSK settle directly and 400 WHSK go through HSKSwap."],
  ["The seller sets a floor and the buyer sets a ceiling.", "The engine searches prices and fees to meet each trader’s savings floor.",
    "Both traders clear their signed savings requirements before settlement."],
];

for (const [index, row] of retail.cases.entries()) {
  const selected = row.selected;
  const seller = selected.sides.find(({ role }) => role === "seller");
  const buyer = selected.sides.find(({ role }) => role === "buyer");
  assert(Number(seller.estimatedNetSavingsUSDT) > 0 && Number(buyer.estimatedNetSavingsUSDT) > 0);
  assert.equal(row.receipt.status, 1);
  const confirmed = observed.find((event) => event.event === "TRANSACTION_CONFIRMED" && event.tx_hash === row.receipt.transactionHash);
  assert(confirmed);
  const routeLog = observed.slice(0, observed.indexOf(confirmed)).findLast((event) => event.event === "OPTIMAL_ROUTE_SELECTED");
  assert.equal(routeLog.route, selected.kind);
  const fee = row.receipt.participants.reduce((sum, party) => sum + Number(party.serviceFeeUSDT), 0);
  const phase = retailCaptions[index];
  const hybrid = index === 1;
  const priceCase = index === 2;
  const directWHSK = selected.legs.reduce((sum, leg) => sum + Number(leg.whsk), 0);
  const source = (label, seconds, caption, extra) => withPath("retail", row.markers[label].filename, seconds, caption, extra);
  const outcomeProof = [["Direct price", row.priceUSDTperWHSK.toFixed(9) + " USDT / WHSK"],
    ["Charged service fee", usdt(fee)], ["Buyer estimated net savings", signed(buyer.estimatedNetSavingsUSDT)],
    ["Seller estimated net savings", signed(seller.estimatedNetSavingsUSDT)],
    ["Combined estimated net savings", signed(selected.totalEstimatedSavingsUSDT)]];
  const routeProof = [["Matched directly", lots(directWHSK) + " WHSK"], ["HSKSwap remainder", lots(selected.dexWHSK) + " WHSK"],
    ["DEX-only seller gets / buyer pays", usdt(seller.dexBenchmarkGrossUSDT) + " / " + usdt(buyer.dexBenchmarkGrossUSDT)],
    ["Fork seller got / buyer paid", usdt(row.receipt.participants.find(({ role }) => role === "seller").usdtReceived) + " / " + usdt(row.receipt.participants.find(({ role }) => role === "buyer").usdtSpent)],
    ["Combined estimated net savings", signed(selected.totalEstimatedSavingsUSDT)]];
  const optimizedProof = [["Signed price range", row.sellerFloor + "–" + row.buyerCeiling + " USDT / WHSK"],
    ["Midpoint / selected price", row.midpointUSDTperWHSK.toFixed(9) + " / " + row.priceUSDTperWHSK.toFixed(9)],
    ["Buyer signed savings floor", usdt(row.buyerSaving)],
    ["Service fee floor (cost + profit)", micro(row.receipt.configuredOperatorCostMicroUSDT) + " + " + micro(row.receipt.configuredOperatorProfitMicroUSDT)],
    ["Selected fee / buyer’s signed cap", usdt(fee) + " / " + usdt(row.buyerFeeCap)]];
  const movie = row.video && existsSync(join(capture, "retail", row.video)) && statSync(join(capture, "retail", row.video)).size > 0;
  const buyerTake = movie
    ? withPath("retail", row.video, priceCase ? 4.5 : 2.7, phase[0], { start: Math.max(0, row.markers.buyer.atSeconds - 0.2) })
    : source("buyer", priceCase ? 4.5 : 2.7, phase[0]);
  buyerTake.proof = [["Pending buy", lots(row.buyerQuantity) + " WHSK ≤ " + row.buyerCeiling],
    ["Incoming sell", lots(row.sellerQuantity) + " WHSK ≥ " + row.sellerFloor], ["Settlement pair", "WHSK / USDT"]];
  buyerTake.events = index === 0 ? readOnly("retail") : ["Compare signed order terms"];
  const plan = {
    proofTitle: priceCase ? "Price optimization" : "DEX comparison",
    proof: priceCase ? optimizedProof : routeProof,
    events: [hybrid ? "DIRECT_MATCH · insufficient opposite quantity" : "Opposing order found · 1",
      "OPTIMAL_ROUTE_SELECTED · " + routeLog.route, "Ranking · combined net savings"],
  };
  const receipt = { proofTitle: "Local settlement result", proof: outcomeProof, events: [confirmed.event + " · status 1"] };
  const quoteTake = source("quote", priceCase ? 5.5 : 3.3, phase[1], plan);
  const resultTake = source("confirmed", priceCase ? 5 : 4, phase[2], receipt);
  if (movie) {
    resultTake.path = join("retail", row.video);
    resultTake.start = row.markers.confirmed.atSeconds;
  }
  scenes.push({
    id: row.id, tag: retailTag,
    title: ["Full direct settlement", "Direct settlement + HSKSwap", "Price and service fee optimization"][index],
    shots: [buyerTake, quoteTake, resultTake],
  });
}

const privacy = [["Order submission", "Sealed ciphertext"], ["Order storage", "Encrypted private ledger"],
  ["Cross-account read", "HTTP " + inst.unauthorizedRead], ["External RFQ requests", String(inst.externalRequests)]];
scenes.push({
  id: "case4", title: "Institutional order fills immediately", tag: instTag,
  proofTitle: "Private route comparison",
  proof: case4.route.map(({ participant, lots: amount }) => [participant, lots(amount) + " WHSK lots"]).concat([
    ["Seller net, selected / single", micro(case4.sellerNetMicroUSDT) + " / " + micro(case4.alternativeNetMicroUSDT)],
    ["Total seller costs", micro(case4.costsMicroUSDT)],
  ]),
  events: ["Authorized size and limits verified", "MOCK ledger · FILLED"],
  shots: [
    withPath("institution", "case4.mp4", 4.5, "A sealed order crosses pre-registered, authorized liquidity.", {
      proofTitle: "Private order controls", proof: privacy, events: readOnly("institutional"),
    }),
    withPath("institution", "case4.png", 5.5, "Two authorized counterparties beat the single-route quote and fill the order."),
  ],
}, {
  id: "case5", title: "Institutional order stays pending", tag: instTag,
  proofTitle: "Matching result",
  proof: [["Required size", lots(case5.remainingLots) + " WETH lots"], ["Eligible size", lots(case5.eligibleLots) + " WETH lots"],
    ["Reason", "Insufficient authorized size"], ["External RFQ", String(inst.externalRequests)]],
  events: ["Unapproved liquidity excluded", "PENDING · no ledger movement"],
  shots: [withPath("institution", "case5.mp4", 10, "The order needs 100 lots. Only 40 qualify, so it stays pending.")],
}, {
  id: "case6", title: "New liquidity triggers automatic settlement", tag: instTag,
  proofTitle: "Private order status",
  shots: [
    withPath("institution", "case6.mp4", 4.8, "A new authorized market-maker order adds 60 WETH lots.", {
      start: Math.max(0, case6.timestamps.authorizedArrival - 1.8),
      proof: [["Same order fingerprint", case6.orderFingerprint], ["Initial status", "PENDING · " + case5.eligibleLots + " eligible lots"],
        ["New authorized size", String(case6.addedLots) + " WETH lots"]],
      events: ["Sealed order received", "Pending mandate re-evaluated"],
    }),
    withPath("institution", "case6.png", 10.2, "The existing order fills automatically under its signed settlement authorization.", {
      proof: [["Same order fingerprint", case6.orderFingerprint], ["After", "FILLED · " + case6.fillLots + " WETH lots"],
        ...(case6.sellerNetMicroUSDT == null ? [] : [["Seller net / cost", micro(case6.sellerNetMicroUSDT) + " / " + micro(case6.costsMicroUSDT)]]),
        ["Manual settlement calls", String(inst.manualSettlements)], ["Mock ledger", case6.reconciled ? "Balances reconciled" : "Unverified"]],
      events: ["Authorized size, price and costs verified", "Counterparties see their own fills"],
    }),
  ],
});

const closing = retail.cases[2];
scenes.push({
  id: "receipt", title: "On-chain proof from the local fork", tag: retailTag, proofTitle: "Anvil transaction receipt",
  proof: [["Transaction hash", closing.receipt.transactionHash], ["Chain ID / receipt status", retail.chainId + " / " + closing.receipt.status],
    ["Local block / gas used", lots(closing.receipt.blockNumber) + " / " + lots(closing.receipt.gasUsed)],
    ["Upstream fork block", lots(retail.upstreamBlock)]],
  events: ["Contract settlement · 3 receipts checked", "Institutional settlement · MOCK",
    "Qwen3 API · " + (ai.retail.provider.llmCalls + ai.institutional.provider.llmCalls) + " read-only calls"],
  shots: [withPath("retail", closing.markers.confirmed.filename, 10,
    "Three retail trades settled on a local HashKey fork. Institutional fills used a mock ledger.")],
});

mkdirSync(output, { recursive: true });
writeFileSync(join(capture, "timeline.json"), JSON.stringify({ scenes }, null, 2) + "\n");
writeFileSync(join(output, "scenario-evidence.json"), JSON.stringify({ retail, institutional: inst, model: ai }, null, 2) + "\n");
writeFileSync(join(output, "retail-engine-trace.jsonl"), readFileSync(trace));

const time = (seconds) => String(Math.floor(seconds / 60)).padStart(2, "0") + ":" + String(Math.floor(seconds % 60)).padStart(2, "0");
let elapsed = 0;
const table = scenes.map((scene) => {
  const begin = elapsed;
  elapsed += scene.shots.reduce((sum, shot) => sum + shot.duration, 0);
  return `| ${time(begin)}–${time(elapsed)} | ${scene.title} | ${scene.shots.at(-1).caption} |`;
});
writeFileSync(join(output, "Timeline.md"), "# HSK Dual-Market film timeline\n\n| Time | Scene | Final English caption |\n|---|---|---|\n" + table.join("\n") + "\n\nThe MP4 includes all English captions. The separate English.srt contains the captions for every edit.\n");
