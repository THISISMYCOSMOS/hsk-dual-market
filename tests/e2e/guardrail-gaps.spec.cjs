// Closes the "No test" rows of docs/dual-market/USER-ACTION-GUARDRAILS.md:
// wrong-chain switch buttons, fork insufficient balance, and INVALID_LIMIT_PRICE wording.
// Needs HSK_E2E_URL (default build) and HSK_E2E_133_URL (VITE_HSK_SETTLEMENT_CHAIN=133 build); no backend.
const { createRequire } = require("node:module");
const path = require("node:path");
const local = createRequire(path.resolve(__dirname, "../../frontend/package.json"));
const { test, expect } = local("@playwright/test");
const { hashTypedData, keccak256 } = local("viem");

const DEFAULT = process.env.HSK_E2E_URL;
const BUILD_133 = process.env.HSK_E2E_133_URL;
const OWNER = "0x1111111111111111111111111111111111111111";

const mockWallet = (page, chainHex) =>
  page.addInitScript(([account, chain]) => Object.defineProperty(window, "ethereum", { value: {
    request: async ({ method }) => {
      if (method === "eth_chainId") return chain;
      if (method === "eth_requestAccounts" || method === "eth_accounts") return [account];
      throw new Error("Unexpected wallet request " + method);
    },
    on() {}, removeListener() {},
  } }), [OWNER, chainHex]);

// Any JSON-RPC to the public endpoints answers as the chain the wallet is not on.
const mockRpc = (page, pattern, chainHex) =>
  page.route(pattern, async (route) => {
    const body = route.request().postDataJSON();
    const answer = (call) => call.method === "eth_chainId" ? chainHex
      : call.method === "eth_blockNumber" ? "0x1"
      : call.method === "eth_getBalance" || call.method === "eth_call" ? "0x" + "0".repeat(64)
      : null;
    await route.fulfill({ json: Array.isArray(body)
      ? body.map((c) => ({ jsonrpc: "2.0", id: c.id, result: answer(c) }))
      : { jsonrpc: "2.0", id: body.id, result: answer(body) } });
  });

test("default build: a wallet on the wrong chain sees Switch to HashKey Chain on Trade", async ({ page }) => {
  test.skip(!DEFAULT, "HSK_E2E_URL (default build) is not set");
  await mockWallet(page, "0x1"); // Ethereum mainnet, neither 177 nor 133
  await mockRpc(page, /mainnet\.hsk\.xyz/, "0xb1");
  await page.goto(DEFAULT + "#Trade");
  await page.getByRole("button", { name: "Connect wallet" }).click();
  await expect(page.getByText("Chain 1", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Switch to HashKey Chain" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Switch to HashKey Testnet" })).toHaveCount(0);
});

test("133 build: a wallet on the wrong chain sees Switch to HashKey Testnet off the Trade page", async ({ page }) => {
  test.skip(!BUILD_133, "HSK_E2E_133_URL (a VITE_HSK_SETTLEMENT_CHAIN=133 build) is not set");
  await mockWallet(page, "0x1");
  await mockRpc(page, /testnet\.hsk\.xyz/, "0x85");
  await page.goto(BUILD_133 + "#Execution%20History");
  await page.getByRole("button", { name: "Connect wallet" }).click();
  await expect(page.getByText("Chain 1", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Switch to HashKey Testnet" })).toBeVisible();
});

test("133 build: the Trade page still offers the mainnet switch to a wallet on the wrong chain", async ({ page }) => {
  test.skip(!BUILD_133, "HSK_E2E_133_URL (a VITE_HSK_SETTLEMENT_CHAIN=133 build) is not set");
  await mockWallet(page, "0x1");
  await page.goto(BUILD_133 + "#Trade");
  await page.getByRole("button", { name: "Connect wallet" }).click();
  await expect(page.getByRole("button", { name: "Switch to HashKey Chain" })).toBeVisible();
});

test("local engine signing refuses a wallet on the wrong chain with the 31337 message", async ({ page }) => {
  test.skip(!DEFAULT, "HSK_E2E_URL (default build) is not set");
  await mockWallet(page, "0x1");
  await page.goto(DEFAULT);
  const message = await page.evaluate(async (account) => {
    const { signLocal } = await import("/src/engine.ts");
    try { await signLocal(account, "0x" + "00".repeat(32)); return "signed"; } catch (e) { return e.message; }
  }, OWNER);
  expect(message).toBe("Account or network changed. Switch to local chain 31337.");
});

// Fork order: the wallet is on 31337 and the fork deployment checks out, but the wallet holds nothing.
for (const [side, token] of [["Sell", "WHSK"], ["Buy", "USDT"]]) {
  test(`fork ${side} with an empty wallet says insufficient ${token}`, async ({ page }) => {
    test.skip(!DEFAULT, "HSK_E2E_URL (default build) is not set");
    const contract = "0x2222222222222222222222222222222222222222";
    const operator = "0x3333333333333333333333333333333333333333";
    const code = "0x6001";
    const anchor = "0x8e9ec7357cca666d04911b91bb3f5cf0292a7b4e5150a4e6febe30daa1280bda";
    const fields = ["owner:address", "recipient:address", "tokenIn:address", "tokenOut:address", "orderKind:uint8",
      "amountIn:uint256", "amountOut:uint256", "validAfter:uint256", "deadline:uint256", "nonce:uint256",
      "partiallyFillable:bool", "allowDexFallback:bool", "executionPriority:uint8", "maxFeeAmount:uint256",
      "minImprovementAmount:uint256", "allowedExecutor:address", "allowDex:bool", "immediate:bool"]
      .map((f) => ({ name: f.split(":")[0], type: f.split(":")[1] }));
    await page.addInitScript(([account, wallet]) => Object.defineProperty(window, "ethereum", { value: {
      request: async ({ method }) => {
        const zero = "0x" + "0".repeat(64);
        const hex = (n) => "0x" + n.toString(16);
        switch (method) {
          case "eth_chainId": return "0x7a69";
          case "eth_accounts": case "eth_requestAccounts": return [account];
          case "eth_getCode": return wallet.code;
          case "eth_getBlockByNumber": return { number: hex(30592078), hash: wallet.anchor, parentHash: zero, timestamp: "0x1",
            nonce: "0x0000000000000000", sha3Uncles: zero, logsBloom: "0x" + "0".repeat(512), transactionsRoot: zero, stateRoot: zero,
            receiptsRoot: zero, miner: account, difficulty: "0x0", totalDifficulty: "0x0", extraData: "0x", size: "0x1", gasLimit: "0x1",
            gasUsed: "0x0", transactions: [], uncles: [] };
          case "eth_call": return zero; // balanceOf and allowance are both 0
          default: throw new Error("Unexpected wallet request " + method);
        }
      },
      on() {}, removeListener() {},
    } }), [OWNER, { code, anchor }]);
    await page.route("**/engine/integration/fork", (route) => route.fulfill({ json: {
      chainId: 31337, anchor, contract, operator, codeHash: keccak256(code), wallets: [OWNER] } }));
    await page.route("**/engine/orders/settlement-typed-data", (route) => {
      const o = route.request().postDataJSON();
      const sell = o.kind === "EXACT_IN";
      const message = { owner: o.maker, recipient: o.maker, tokenIn: o.tokenIn, tokenOut: o.tokenOut, orderKind: sell ? 0 : 1,
        amountIn: sell ? o.fixedAmount : o.limitAmount, amountOut: sell ? o.limitAmount : o.fixedAmount, validAfter: "0",
        deadline: o.expiry, nonce: o.nonce, partiallyFillable: o.allowPartial, allowDexFallback: o.allowFallback,
        executionPriority: o.priority === "SPEED" ? 1 : 0,
        maxFeeAmount: BigInt(o.maxServiceFee) < BigInt(o.maxCost) ? o.maxServiceFee : o.maxCost,
        minImprovementAmount: o.minSaving, allowedExecutor: operator, allowDex: o.allowDex, immediate: o.timing === "IMMEDIATE" };
      return route.fulfill({ json: { domain: { name: "HSK Smart Execution", version: "1", chainId: 31337, verifyingContract: contract },
        types: { Order: fields }, primaryType: "Order", message } });
    });
    await page.goto(DEFAULT);
    const result = await page.evaluate(async (args) => {
      const { submitFork } = await import("/src/forkOrder.ts");
      try { await submitFork(args.side, "1", "0.08", "0", "1", true, () => {}); return "submitted"; } catch (e) { return e.message; }
    }, { side });
    expect(result).toBe(`The connected wallet has insufficient ${token} on this fork. Use a funded local account.`);
    expect(hashTypedData).toBeTruthy();
  });
}

test("a server INVALID_LIMIT_PRICE reaches the retail quote as a plain sentence", async ({ page }) => {
  test.skip(!DEFAULT, "HSK_E2E_URL (default build) is not set");
  await page.route("**/engine/**", (route) => {
    const url = route.request().url();
    if (url.endsWith("/retail/preview")) return route.fulfill({ status: 422, json: { detail: "INVALID_LIMIT_PRICE" } });
    if (url.endsWith("/agent/status")) return route.fulfill({ json: { mode: "MOCK" } });
    return route.fulfill({ status: 503, json: {} });
  });
  await page.goto(DEFAULT);
  await page.getByRole("button", { name: "Market", exact: true }).click();
  await page.getByRole("button", { name: "Retail", exact: true }).click();
  await page.getByLabel("WHSK quantity").fill("0.000001");
  await page.getByLabel(/Maximum purchase price|Minimum sale price/).fill("0.08");
  await page.getByRole("button", { name: "Get quote" }).click();
  const alert = page.getByRole("alert").filter({ hasText: /limit price/i });
  await expect(alert).toContainText("The limit price does not work with this quantity. Enter a higher price or a larger quantity.");
  await expect(page.locator("body")).not.toContainText("INVALID_LIMIT_PRICE");
  await expect(page.locator("body")).not.toContainText("Execution API 422");
});
