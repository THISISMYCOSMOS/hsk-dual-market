const { createRequire } = require("node:module");
const { resolve } = require("node:path");
const fromFrontend = createRequire(
  resolve(__dirname, "../../frontend/package.json"),
);
const { test, expect } = fromFrontend("@playwright/test");
const { privateKeyToAccount, generatePrivateKey } =
  fromFrontend("viem/accounts");
const { hashTypedData } = fromFrontend("viem");
const localAccount = () => privateKeyToAccount(generatePrivateKey());

async function wallet(page, user) {
  // In-memory test signer accepts only sandbox typed data. No transaction RPC.
  await page.exposeFunction("signFixture", async (serialized) => {
    const t = JSON.parse(serialized);
    if (
      t.domain.chainId !== 31337 ||
      t.domain.name !== "HSK Smart Execution Sandbox"
    )
      throw Error("unexpected domain");
    return user.signTypedData(t);
  });
  await page.addInitScript(
    ({ address }) => {
      const handlers = {};
      window.fixtureChain = "0x7a69";
      window.changeChain = (id) => {
        window.fixtureChain = id;
        handlers.chainChanged?.();
      };
      window.ethereum = {
        on: (name, fn) => {
          handlers[name] = fn;
        },
        removeListener: (name) => {
          delete handlers[name];
        },
        request: async ({ method, params }) => {
          if (method === "eth_accounts" || method === "eth_requestAccounts")
            return [address];
          if (method === "eth_chainId") return window.fixtureChain;
          if (method === "eth_signTypedData_v4")
            return window.signFixture(params[1]);
          throw Error("Unexpected method " + method);
        },
      };
    },
    { address: user.address },
  );
}
async function register(request, who, overrides = {}) {
  const sell = overrides.kind !== "EXACT_OUT";
  const whsk = "0xb210d2120d57b758ee163cffb43e73728c471cf1",
    usdt = "0xf1b50ed67a9e2cc94ad3c477779e2d4cbfff9029";
  const order = {
    maker: who.address,
    tokenIn: sell ? whsk : usdt,
    tokenOut: sell ? usdt : whsk,
    kind: "EXACT_IN",
    fixedAmount: (1000n * 10n ** 18n).toString(),
    limitAmount: sell ? "79000000" : "83000000",
    nonce: crypto.getRandomValues(new Uint32Array(1))[0].toString(),
    expiry: String(Math.floor(Date.now() / 1000) + 300),
    timing: "LIMIT",
    allowPartial: true,
    allowDex: false,
    allowFallback: false,
    priority: "SAVINGS",
    // Measured MOCK costs: settlement fee share 19324 + first approval 1880 per wallet.
    maxCost: "100000",
    maxServiceFee: "100000",
    minSaving: "1000",
    ...overrides,
  };
  const typed = await (
    await request.post("/engine/orders/typed-data", { data: order })
  ).json();
  const body = { order, signature: await who.signTypedData(typed) };
  const post = () => request.post("/engine/orders", { data: body });
  const res = await post();
  expect(res.ok(), await res.text()).toBeTruthy();
  const view = await res.json();
  expect(view.orderId).toBe(hashTypedData(typed));
  return { view, post };
}
test("wallet → reviewed typed data → database → own off-chain cancellation", async ({
  page,
  request,
}) => {
  const user = localAccount();
  await wallet(page, user);
  await page.goto("/#Order%20Entry");
  await page.getByRole("button", { name: "Connect wallet" }).click();
  await page
    .getByLabel("Draft an order")
    .fill("Sell 77 WHSK at 0.089 USDT or higher.");
  await page.getByRole("button", { name: "Extract terms" }).click();
  await page.getByRole("button", { name: "Apply terms" }).click();
  await expect(page.getByLabel("Quantity (WHSK)", { exact: true })).toHaveValue("77");
  await page.getByRole("button", { name: "Review order" }).click();
  await page.getByRole("button", { name: "Sign & place order" }).click();
  await expect(page.getByRole("status", { name: "Order registration" })).toContainText("Registered");
  await page.getByRole("link", { name: "Orderbook" }).click();
  await expect(
    page.getByRole("cell", { name: "OPEN", exact: true }).first(),
  ).toBeVisible();
  await page.getByRole("button", { name: "Cancel off-chain" }).click();
  await expect(page.getByRole("cell", { name: "CANCELLED" })).toBeVisible();
  const all = await (await request.get("/engine/orders")).json();
  expect(all.find((o) => o.order.maker === user.address).status).toBe(
    "CANCELLED",
  );
  expect(JSON.stringify(all)).not.toContain("signature");
});
test("chain change invalidates signature review", async ({ page }) => {
  await wallet(page, localAccount());
  await page.goto("/#Order%20Entry");
  await page.getByRole("button", { name: "Connect wallet" }).click();
  await page.getByRole("button", { name: "Review order" }).click();
  await expect(
    page.getByRole("button", { name: "Sign & place order" }),
  ).toBeVisible();
  await page.evaluate(() => window.changeChain("0x1"));
  await expect(
    page.getByRole("button", { name: "Sign & place order" }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Review order" }).click();
  await expect(page.getByRole("alert")).toContainText("31337");
});
for (const [route, makers] of [
  ["DIRECT_MATCH", [1000]],
  ["HYBRID_MATCH", [600]],
  ["MULTI_ORDER_MATCH", [400, 600]],
]) {
  test(
    "event worker and reconciled mock receipt · " + route,
    async ({ request, page }) => {
      for (const qty of makers) {
        await register(request, localAccount(), {
          kind: "EXACT_OUT",
          fixedAmount: (BigInt(qty) * 10n ** 18n).toString(),
          limitAmount: String(qty * 83000),
          allowPartial: false,
        });
      }
      const taker = await register(request, localAccount(), {
        timing: "IMMEDIATE",
        allowDex: true,
        allowPartial: false,
      });
      await expect
        .poll(
          async () =>
            (
              await (
                await request.get("/engine/orders/" + taker.view.orderId)
              ).json()
            ).status,
        )
        .toBe("FILLED");
      const receipts = await (await request.get("/engine/executions")).json();
      const match = receipts.find((r) =>
        r.receipt.participants.some((p) => p.orderId === taker.view.orderId),
      );
      expect(match.receipt.transactionHash).toBeNull();
      const plan = await (
        await request.get("/engine/executions/" + match.id + "/comparison")
      ).json();
      expect(plan.comparison.selected.kind).toBe(route);
      expect(plan.comparison.selected.savings).toHaveLength(makers.length + 1);
      expect(plan.comparison.selected.dexFixed).toBe(
        route === "HYBRID_MATCH" ? String(400n * 10n ** 18n) : "0",
      );
      await page.goto("/#Execution%20History");
      await expect(
        page.getByText("#" + match.id + " · MOCK_CONFIRMED", { exact: true }),
      ).toBeVisible();
      await page.goto("/#Agent%20Activity");
      await expect(
        page.getByRole("heading", { name: "RECONCILIATION" }).first(),
      ).toBeVisible();
    },
  );
}
test("uneconomic immediate order and idempotent duplicate create no execution", async ({
  request,
}) => {
  const count = async () =>
    (await (await request.get("/engine/executions")).json()).length;
  const before = await count();
  const taker = await register(request, localAccount(), {
    timing: "IMMEDIATE",
    minSaving: "999000000",
  });
  await expect
    .poll(
      async () =>
        (
          await (
            await request.get("/engine/orders/" + taker.view.orderId)
          ).json()
        ).status,
    )
    .toBe("UNFILLED");
  const duplicate = await taker.post();
  expect((await duplicate.json()).orderId).toBe(taker.view.orderId);
  expect(await count()).toBe(before);
});
test("mobile archive review and unavailable market never show a transaction receipt", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#Analytics%20%26%20Verification");
  await page.getByLabel("Verification scenario").selectOption("too_costly");
  await expect(page.getByText("Additional costs exceed potential savings")).toBeVisible();
  await expect(page.getByRole("rowheader", { name: /RFQ/i })).toHaveCount(0);
  await page.getByRole("link", { name: "Trade", exact: false }).click();
  await page.route("**/market/quote?**", (r) =>
    r.fulfill({ status: 503, json: { error: "RPC_UNAVAILABLE" } }),
  );
  await page.route("https://mainnet.hsk.xyz/**", (r) => r.abort());
  await page.getByRole("button", { name: "Get live DEX quote" }).click();
  await expect(page.getByRole("alert")).toContainText("Quote unavailable");
  await expect(
    page.getByRole("button", { name: "Review final terms" }),
  ).toBeDisabled();
  expect(
    await page.evaluate(() => document.body.scrollWidth <= innerWidth),
  ).toBeTruthy();
});

test("retail preorder carries the draft into a signed limit order", async ({
  page,
  request,
}) => {
  const user = localAccount();
  await wallet(page, user);
  await page.goto("/");
  await page.getByRole("button", { name: "Market", exact: true }).click();
  await page.getByRole("button", { name: "Buy", exact: true }).click();
  await page.getByLabel("WHSK quantity").fill("123");
  await page.getByRole("button", { name: "Limit", exact: true }).click();
  const dialog = page.getByRole("region", { name: "Retail pre-order" });
  await expect(dialog.getByLabel("Side", { exact: true })).toHaveValue("BUY");
  await expect(dialog.getByLabel("Pay with", { exact: true })).toHaveCount(0);
  await expect(dialog.getByLabel("Receive", { exact: true })).toHaveCount(0);
  await expect(dialog.getByLabel("Quantity (WHSK)")).toHaveValue("123");
  await dialog.getByText("Execution settings", { exact: true }).click();
  await expect(dialog.getByLabel("Maximum cost (USDT)")).toBeVisible();
  await expect(dialog).not.toContainText(/[가-힣]/);
  await dialog.getByText("Execution settings", { exact: true }).click();
  await dialog.getByLabel(/^Maximum purchase price/).fill("0.075");
  await dialog.getByRole("button", { name: "Connect wallet" }).click();
  await expect(
    dialog.getByRole("button", { name: /Disconnect/ }),
  ).toBeVisible();
  await dialog.getByRole("button", { name: "Review order" }).click();
  await expect(dialog).toContainText("Pay at most 9.225 USDT");
  await expect(dialog).not.toContainText(/[가-힣]/);
  await dialog.getByRole("button", { name: "Sign & place order" }).click();
  await expect(dialog.getByRole("status")).toContainText("Order submitted.");
  const history = page.getByRole("region", { name: "Your conditional orders" });
  await expect(history).toContainText("Pending");
  await page.reload();
  await page.getByRole("button", { name: "Limit", exact: true }).click();
  await expect(history).toContainText("Buy 123 WHSK");
  await expect(history).toContainText("Pending");
  const orders = await (await request.get("/engine/orders")).json();
  expect(orders.find((o) => o.order.maker === user.address)).toMatchObject({
    status: "OPEN",
    order: {
      timing: "LIMIT",
      kind: "EXACT_OUT",
      fixedAmount: (123n * 10n ** 18n).toString(),
      limitAmount: "9225000",
    },
  });
});

test("retail crossing pre-order fills against a signed resting order", async ({
  page,
  request,
}) => {
  const maker = await register(request, localAccount(), {
    kind: "EXACT_OUT",
    limitAmount: "84000000",
    allowPartial: false,
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Market", exact: true }).click();
  await page.getByRole("button", { name: "Limit", exact: true }).click();
  const form = page.getByRole("region", { name: "Retail pre-order" });
  await expect(form).toContainText("Local account");
  if (process.env.HSK_CAPTURE) {
    await page.setViewportSize({ width: 1440, height: 810 });
    await page.screenshot({
      animations: "disabled",
      path: resolve(__dirname, "../../.runtime/reports/retail-preorders.png"),
    });
  }
  await form.getByRole("button", { name: "Connect wallet" }).click();
  await expect(form.getByRole("alert")).toHaveText(
    "Open an EVM wallet extension and reconnect.",
  );
  const price = form.getByLabel(/^Minimum sale price/);
  await price.fill("0");
  await expect(price).toHaveValue("0");
  await form.getByRole("button", { name: "Review order" }).click();
  await expect(form).toContainText(
    "Invalid quantity, price or expiry.",
  );
  await price.fill("0.079");
  await form.getByRole("button", { name: "Review order" }).click();
  await form.getByRole("button", { name: "Sign & place order" }).click();
  await expect(
    page.getByRole("region", { name: "Your conditional orders" }),
  ).toContainText("Filled (mock)");
  await expect
    .poll(
      async () =>
        (
          await (
            await request.get("/engine/orders/" + maker.view.orderId)
          ).json()
        ).status,
    )
    .toBe("FILLED");
});

test("a resting retail seller fills automatically when a second trader places a qualifying buy", async ({ page, browser }) => {
  const other = await browser.newContext({ baseURL: "http://127.0.0.1:5188" });
  try {
    const buyer = await other.newPage();
    async function place(tab, side, price) {
      await tab.goto("/");
      const form = tab.getByRole("region", { name: "Retail pre-order" });
      await form.getByLabel("Side", { exact: true }).selectOption(side);
      await form.getByLabel("Quantity (WHSK)").fill("777");
      await form.getByLabel(side === "BUY" ? /^Maximum purchase price/ : /^Minimum sale price/).fill(price);
      await form.getByText("Execution settings", { exact: true }).click();
      await form.getByLabel("Maximum cost (USDT)").fill("0.20");
      await form.getByLabel("Maximum service fee (USDT)").fill("0.05");
      await form.getByRole("button", { name: "Review order" }).click();
      await form.getByRole("button", { name: "Sign & place order" }).click();
      return tab.getByRole("region", { name: "Your conditional orders" });
    }
    const sellerHistory = await place(page, "SELL", "0.079");
    await expect(sellerHistory).toContainText("Pending");
    const buyerHistory = await place(buyer, "BUY", "0.084");
    for (const history of [sellerHistory, buyerHistory]) {
      await expect(history).toContainText("Filled (mock)");
      await expect(history).toContainText(/Net savings · 0\.[0-9]*[1-9][0-9]* USDT/);
    }
  } finally {
    await other.close();
  }
});
