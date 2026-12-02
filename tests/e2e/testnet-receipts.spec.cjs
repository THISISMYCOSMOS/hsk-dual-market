// Retail testnet receipt card and wallet balances on HashKey testnet 133.
const { createRequire } = require("node:module");
const path = require("node:path");
const local = createRequire(path.resolve(__dirname, "../../frontend/package.json"));
const { test, expect } = local("@playwright/test");
const evidence = require("../../frontend/public/evidence/retail-testnet.json");

const card = (page) => page.getByRole("region", { name: "Retail testnet settlement receipt" });
const row = (page, side) => card(page).getByRole("row").filter({ has: page.getByRole("cell", { name: side, exact: true }) });

test("retail receipt card shows the recorded 133 settlement", async ({ page }) => {
  await page.goto("/#Execution%20History");
  await expect(card(page)).toBeVisible();
  await expect(card(page).getByRole("link", { name: new RegExp(evidence.settlementTx) }))
    .toHaveAttribute("href", "https://testnet-explorer.hskchain.net/tx/" + evidence.settlementTx);
  await expect(card(page).getByText(`${evidence.block} / Success · DIRECT_MATCH`)).toBeVisible();
  await expect(row(page, "Seller")).toContainText("0.012 WHSK");
  await expect(row(page, "Seller")).toContainText("0.000928 tUSDT");
  await expect(row(page, "Seller")).toContainText("would receive 0.000906 tUSDT");
  await expect(row(page, "Buyer")).toContainText("0.000999 tUSDT");
  await expect(row(page, "Buyer")).toContainText("would pay 0.001021 tUSDT");
  await expect(card(page)).toContainText("not the size of a real saving");
});

test("receipt card assigns sides from the filled WHSK, not from raw amount size", async ({ page }) => {
  // A seller of 500 wei WHSK gets 928 micro-tUSDT: the seller's raw "spent" is smaller than "received".
  const fills = {
    a: { spent: "500", received: "928", feeUSDT: "36", cumulativeWHSK: "500", benchmarkUSDT: "906" },
    b: { spent: "999", received: "500", feeUSDT: "35", cumulativeWHSK: "500", benchmarkUSDT: "1021" },
  };
  await page.route("**/evidence/retail-testnet.json", (route) =>
    route.fulfill({ json: { ...evidence, report: { ...evidence.report, fills } } }));
  await page.goto("/#Execution%20History");
  await expect(row(page, "Seller")).toContainText("0.000928 tUSDT");
  await expect(row(page, "Seller")).toContainText("would receive 0.000906 tUSDT");
  await expect(row(page, "Buyer")).toContainText("0.000999 tUSDT");
  await expect(row(page, "Buyer")).toContainText("would pay 0.001021 tUSDT");
});

// Needs a frontend served with VITE_HSK_SETTLEMENT_CHAIN=133; its URL goes in HSK_E2E_133_URL.
test("a wallet on 133 sees testnet HSK, WHSK and tUSDT balances", async ({ page }) => {
  test.skip(!process.env.HSK_E2E_133_URL, "HSK_E2E_133_URL (a VITE_HSK_SETTLEMENT_CHAIN=133 build) is not set");
  const owner = "0x1111111111111111111111111111111111111111";
  await page.addInitScript((account) => Object.defineProperty(window, "ethereum", { value: {
    request: async ({ method }) => {
      if (method === "eth_chainId") return "0x85";
      if (method === "eth_requestAccounts" || method === "eth_accounts") return [account];
      throw new Error("Unexpected wallet request " + method);
    },
    on() {}, removeListener() {},
  } }), owner);
  const tokens = { "0xca8aaceec5db1e91b9ed3a344ba026c4a2b3ebf6": 5n * 10n ** 16n, "0x23f4b4fe3f83c4d9bb835beaad949d35d8a87640": 1234567n };
  const reads = [];
  await page.route("https://testnet.hsk.xyz/**", async (route) => {
    const body = route.request().postDataJSON();
    const answer = (call) => {
      reads.push(call.method);
      const hex = (n) => "0x" + n.toString(16);
      if (call.method === "eth_chainId") return "0x85";
      if (call.method === "eth_blockNumber") return hex(36521165n);
      if (call.method === "eth_getBalance") return hex(2n * 10n ** 18n);
      if (call.method === "eth_call") return "0x" + (tokens[call.params[0].to.toLowerCase()] ?? 0n).toString(16).padStart(64, "0");
      throw new Error("Unexpected RPC " + call.method);
    };
    const json = Array.isArray(body)
      ? body.map((call) => ({ jsonrpc: "2.0", id: call.id, result: answer(call) }))
      : { jsonrpc: "2.0", id: body.id, result: answer(body) };
    await route.fulfill({ json });
  });
  await page.goto(process.env.HSK_E2E_133_URL + "#Execution%20History");
  await expect(page.getByTestId("settlement-chain")).toContainText("133");
  await page.getByRole("button", { name: "Connect wallet" }).click();
  await expect(page.getByText(/Testnet HSK \/ WHSK \/ tUSDT · 2(\.0+)? \/ 0\.05 \/ 1\.234567/)).toBeVisible();
  expect(reads).toContain("eth_call");
});
