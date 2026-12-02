const { createRequire } = require("node:module");
const path = require("node:path");
const local = createRequire(
  path.resolve(__dirname, "../../frontend/package.json"),
);
const { test, expect } = local("@playwright/test");

async function openLocalInstitutional(page, pair = "WETH/USD") {
  await page.getByRole("button", { name: "Institutional", exact: true }).click();
  await page.getByLabel("Trading pair", { exact: true }).selectOption(pair);
}

async function selectInstitutionalPair(page, side, pair) {
  await page.getByRole("group", { name: "Order side" }).getByRole("button", { name: side, exact: true }).click();
  await page.getByLabel("Trading pair", { exact: true }).selectOption(pair);
}

async function placeInstitutionalLimit(page) {
  const [response] = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url().endsWith("/institutional/preorders") &&
        response.request().method() === "POST",
    ),
    page.getByRole("button", { name: "Place order", exact: true }).click(),
  ]);
  expect(response.ok()).toBe(true);
  return response.json();
}

async function openLocalOrderBook(page) {
  await page.locator("summary").filter({ hasText: /^Order book$/ }).click();
  const book = page.getByRole("region", { name: "Institutional order book" });
  await expect(book).toBeVisible();
  return book;
}

async function expectSpotQuoteWithoutDepth(page) {
  const result = page.getByRole("region", { name: "Trade result", exact: true });
  await expect(result).toBeVisible();
  await expect(result.getByRole("table")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Exchange order book", exact: true })).toHaveCount(0);
  await expect(page.getByText(/^(Best bid|Best ask|Price levels used.*)$/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Refresh", exact: true })).toHaveCount(0);
  return result;
}

test("execution capability is confirmed before trading and read-only spot keeps account tools", async ({ page }) => {
  let available = false;
  await page.route("**/engine/agent/status", (route) =>
    route.fulfill(available ? { json: { mode: "READ_ONLY" } } : { status: 503, json: {} }),
  );
  await page.route("**/institution-api/health", (route) =>
    route.fulfill({ json: { status: "ok", settlement: "MOCK" } }),
  );
  await page.route("**/engine/institutional/hsk-usd", (route) =>
    route.fulfill({ status: 503, json: {} }),
  );
  await page.route("**/engine/institutional/spot/BTCUSD", (route) =>
    route.fulfill({ status: 503, json: {} }),
  );
  const requests = [];
  page.on("request", (request) => requests.push(request.url()));
  await page.goto("/");
  await expect(page.getByRole("alert")).toHaveText("The execution service is unavailable.");
  await expect(page.getByRole("button", { name: "Market", exact: true })).toHaveCount(0);
  available = true;
  await page.getByRole("button", { name: "Retry connection" }).click();
  await expect(page.getByRole("button", { name: "Get Live Quote" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Market", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: "Limit", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "Institutional", exact: true }).click();
  await expect(page.getByRole("heading", { name: "HSK / USD", exact: true })).toBeVisible();
  const account = page.getByRole("button", { name: "Account", exact: true });
  await expect(page.getByRole("button", { name: "Connect account" })).toBeHidden();
  await account.click();
  await expect(page.getByRole("button", { name: "Connect account" })).toBeVisible();
  await page.getByLabel("Trading pair", { exact: true }).selectOption("BTC/USD");
  await expect(page.getByRole("heading", { name: "BTC / USD", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Get quote", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /^(Market|Limit|Place order)$/ })).toHaveCount(0);
  expect(requests.some((url) => url.endsWith("/institutional/execution"))).toBe(false);
});

test("a stale institutional settlement receipt does not lock the workspace", async ({ page }) => {
  await page.addInitScript(() => sessionStorage.setItem("hsk-private-receipt", "old-session"));
  await page.route("**/engine/institutional/execution", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), network: "Local EVM" } });
  });
  await page.route("**/engine/institutional/settlement", (route) =>
    route.fulfill({ status: 404, json: { detail: "NO_SETTLEMENT" } }),
  );
  await page.goto("/");
  await expect(page.getByRole("alert")).toHaveText("The settlement service no longer has this receipt.");
  expect(await page.evaluate(() => sessionStorage.getItem("hsk-private-receipt"))).toBeNull();
  await page.getByRole("button", { name: "Retail", exact: true }).click();
  await expect(page.getByRole("heading", { name: "WHSK / USDT", exact: true })).toBeVisible();
});

test("a lost limit-order response can be retried after reload without duplicating the order", async ({ page }) => {
  const attempts = [];
  await page.route("**/engine/institutional/preorders", async (route) => {
    const request = route.request();
    if (request.method() !== "POST") return route.continue();
    attempts.push({ token: request.headers().authorization, body: request.postData() });
    if (attempts.length === 1) {
      const committed = await route.fetch();
      expect(committed.ok()).toBe(true);
      return route.abort("failed");
    }
    return route.continue();
  });
  await page.goto("/");
  await openLocalInstitutional(page);
  await selectInstitutionalPair(page, "Buy", "ETH/HKD");
  await page.getByLabel("ETH quantity", { exact: true }).fill("0.1");
  await page.getByLabel(/^Maximum purchase price/).fill("20000");
  await page.getByRole("button", { name: "Place order", exact: true }).click();
  const retry = page.getByRole("button", { name: "Retry limit order" });
  await expect(retry).toBeVisible();
  await page.reload();
  await expect(retry).toBeVisible();
  const [replayed] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/institutional/preorders") && response.request().method() === "POST"),
    retry.click(),
  ]);
  expect(replayed.ok()).toBe(true);
  await expect(page.getByText("Confirming limit order…", { exact: true })).toHaveCount(0);
  await expect(retry).toHaveCount(0);
  expect(attempts.length).toBe(2);
  expect(attempts[1].token === attempts[0].token && attempts[1].body === attempts[0].body).toBe(true);
  const depth = await page.request.get("/engine/institutional/orderbook?asset=ETH&quoteCurrency=HKD");
  expect((await depth.json()).bids).toEqual([{ price: "20000", quantity: "0.1" }]);
  await openLocalInstitutional(page);
  const history = page.getByRole("region", { name: "Your orders" });
  await expect(history.getByRole("listitem")).toHaveCount(1);
  await expect(history.getByText("Pending", { exact: true })).toBeVisible();
  await history.getByRole("button", { name: "Cancel order" }).click();
  await expect(history.getByText("Cancelled", { exact: true })).toBeVisible();
});

test("16:9 retail order ticket and institutional envelope", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto("/");
  const retailLimit = page.getByRole("button", { name: "Limit", exact: true });
  await expect(retailLimit).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("region", { name: "Your conditional orders", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Market", exact: true }).click();
  await page.getByRole("button", { name: "Get quote" }).click();
  await expect(page.locator(".saving")).toHaveText("+0.34635");
  const switcher = page.getByRole("group", { name: "Order side", exact: true });
  await switcher.getByRole("button", { name: "Buy", exact: true }).click();
  await expect(
    switcher.getByRole("button", { name: "Buy", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Get quote" }).click();
  await expect(page.locator(".counter span").first()).toHaveText("Estimated spend");
  await switcher.getByRole("button", { name: "Sell", exact: true }).click();
  await page.getByRole("button", { name: "Get quote" }).click();
  await expect(page.locator(".saving")).toHaveText("+0.34635");
  const costs = page.getByRole("group", { name: "Route costs" });
  // Measured MOCK: half of the 0.038648 settlement cost, and the first approval as its own line.
  await expect(costs).toContainText("Service / ops 0.019324");
  await expect(costs).toContainText("Approval 0.00188");
  await expect(costs).toContainText("DEX swap fee included");
  await expect(page.locator("dialog")).not.toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollHeight <= innerHeight,
    ),
  ).toBe(true);
  if (process.env.HSK_CAPTURE)
    await page.screenshot({
      animations: "disabled",
      path: path.resolve(__dirname, "../../.runtime/reports/retail.png"),
    });
  await expect(page.getByRole("button", { name: "Details", exact: true })).toHaveCount(0);
  await expect(page.locator("main")).not.toContainText(/demo|[가-힣]/i);
  await retailLimit.click();
  await expect(page.getByRole("button", { name: "Review order", exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Your conditional orders", exact: true })).toBeVisible();
  await openLocalInstitutional(page);
  await expect(page.getByRole("button", { name: /^(Market|Limit)$/ })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Signed limit", exact: true })).toHaveCount(0);
  await expect(page.getByRole("group", { name: "Approved counterparties", exact: true })).toHaveCount(0);
  await expect(page.getByRole("group", { name: "Allowed routes", exact: true })).toHaveCount(0);
  await selectInstitutionalPair(page, "Sell", "USD/HKD");
  const traffic = [];
  page.on("request", (r) => {
    if (r.method() === "POST") traffic.push([r.url(), r.postData()]);
  });
  const accepted = await placeInstitutionalLimit(page);
  expect(accepted).toMatchObject({
    status: "OPEN",
    result: { side: "Sell", asset: "USD", unit: "HKD" },
  });
  const receipt = page
    .getByRole("region", { name: "Your orders" })
    .locator("li")
    .first();
  await expect(receipt).toContainText("Pending");
  await expect(receipt.getByText("USD / HKD", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(
    traffic.some(
      ([url, body]) =>
        url.endsWith("/institutional/preorders") &&
        Object.keys(JSON.parse(body)).join() === "ciphertext",
    ),
  ).toBe(true);
});

test("direct order entry and route permissions on mobile", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "Market", exact: true }).click();
  await expect(page.getByLabel("Order draft")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Apply draft" })).toHaveCount(0);
  await expect(page.getByLabel("Pay with", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Receive", { exact: true })).toHaveCount(0);
  const floor = page.getByLabel(/^Minimum sale price/);
  const ceiling = page.getByLabel(/^Maximum purchase price/);
  await expect(ceiling).toHaveCount(0);
  await floor.fill("0.080");
  await page.getByRole("button", { name: "Buy", exact: true }).click();
  await expect(floor).toHaveCount(0);
  await expect(ceiling).toHaveValue("");
  await page.getByLabel("WHSK quantity").fill("800");
  await expect(page.getByLabel("WHSK quantity")).toHaveValue("800");
  await expect(
    page.getByRole("button", { name: "Buy", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Get quote" }).click();
  await expect(page.getByRole("status", { name: "Execution status" })).toHaveText("Route Found");
  await expect(page.locator(".saving")).toHaveText(/^\+/);
  const execution = page.getByText("Execution settings", { exact: true });
  await expect(page.getByLabel("Allow residual HSKSwap trade")).toBeHidden();
  await execution.click();
  await expect(page.getByLabel("Allow residual HSKSwap trade")).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});

test("requotes keep the previous estimate visible while the next route loads", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Market", exact: true }).click();
  const saving = page.locator(".saving");
  const trade = page.getByRole("button", { name: "Get quote" });
  for (const [market, expected] of [
    ["Retail", ["+0.34635", "+0.24907", "+0.44368", "+0.31392", "+0.60598"]],
  ]) {
    await page.getByRole("button", { name: market, exact: true }).click();
    if (market === "Institutional") await selectInstitutionalPair(page, "Sell", "USD/HKD");
    await expect(saving).toHaveText("—");
    await trade.click();
    await expect(saving).toHaveText(expected[0]);
    const pattern =
      market === "Retail" ? "**/retail/preview" : "**/institutional/route";
    let release;
    const hold = new Promise((resolve) => {
      release = resolve;
    });
    await page.route(
      pattern,
      async (route) => {
        await hold;
        await route.continue();
      },
      { times: 1 },
    );
    await trade.click();
    await expect(
      page.getByRole("heading", { name: "Previous Net Savings Estimate" }),
    ).toBeVisible();
    await expect(saving).toHaveText(expected[0]);
    release();
    for (let i = 1; i <= 5; i++) {
      if (i > 1) await trade.click();
      await expect(page.getByRole("status", { name: "Execution status" })).toHaveText("Route Found");
      await expect(saving).toHaveText(expected[i % 5]);
      await expect(page.locator(".route-bar")).toHaveText(
        ["60%40%", "45%55%", "75%25%", "55%45%", "100%"][i % 5],
      );
    }
  }
  await page.getByRole("button", { name: "Retail", exact: true }).click();
  await page.getByLabel("WHSK quantity").fill("500");
  await trade.click();
  await expect(page.locator(".route-legend")).toContainText("300 WHSK");
  await expect(saving).toHaveText(/^\+0\./);
  const previous = await saving.textContent();
  let quotes = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/retail/preview")) quotes++;
  });
  await page.getByLabel("WHSK quantity").fill("0");
  await page.waitForTimeout(350);
  expect(quotes).toBe(0);
  await expect(saving).toHaveText(previous);
  await trade.click();
  await expect(saving).toHaveText("N/A");
});

test("retail search displays the combined net estimate", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Market", exact: true }).click();
  await page.getByRole("button", { name: "Buy", exact: true }).click();
  await expect(page.locator(".saving")).toHaveText("—");
  await page.getByRole("button", { name: "Get quote" }).click();
  await expect(page.getByRole("status", { name: "Execution status" })).toHaveText("Route Found");
  await expect(page.locator(".saving")).toHaveText("+0.34682");
});

test("the institutional trading pair stays selected when changing sides and sets both order units", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto("/");
  await openLocalInstitutional(page);
  const pair = page.getByLabel("Trading pair", { exact: true });
  const sides = page.getByRole("group", { name: "Order side" });
  await expect(pair).toHaveCount(1);
  for (const [asset, currency] of [
    ["HSK", "USD"],
    ["BTC", "USD"],
    ["BTC", "HKD"],
    ["ETH", "USD"],
    ["ETH", "HKD"],
  ]) {
    await expect(pair.locator(`option[value="${asset}/${currency}"]`)).toHaveText(
      asset + " / " + currency,
    );
  }
  await expect(
    pair.locator('optgroup[label="Previous markets"] option[value="WETH/USD"]'),
  ).toHaveText("WETH / USD");
  await expect(pair).toHaveValue("WETH/USD");
  await expect(pair.locator("option:checked")).toHaveText("WETH / USD");
  await sides.getByRole("button", { name: "Sell", exact: true }).click();
  await expect(pair).toHaveValue("WETH/USD");
  await expect(pair.locator("option:checked")).toHaveText("WETH / USD");
  await pair.selectOption("USD/HKD");
  await expect(page.getByRole("heading", { name: "USD / HKD", exact: true })).toBeVisible();
  await expect(page.getByLabel("USD quantity", { exact: true })).toBeVisible();
  await expect(sides.getByRole("button", { name: "Sell", exact: true })).toHaveAttribute("aria-pressed", "true");
  const receipt = page.getByRole("region", { name: "Your orders" }).locator("li").first();
  for (const [asset, currency, side] of [
    ["WETH", "USD", "Buy"],
    ["WETH", "HKD", "Sell"],
    ["WBTC", "USD", "Sell"],
    ["WBTC", "HKD", "Buy"],
    ["WHSK", "USD", "Buy"],
    ["WHSK", "HKD", "Sell"],
  ]) {
    await selectInstitutionalPair(page, side, asset + "/" + currency);
    await expect(sides.getByRole("button", { name: side, exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByRole("heading", { name: asset + " / " + currency, exact: true })).toBeVisible();
    await expect(page.getByLabel(asset + " quantity", { exact: true })).toBeVisible();
    if (asset === "WETH" && currency === "HKD") continue;
    const accepted = await placeInstitutionalLimit(page);
    expect(accepted).toMatchObject({
      status: "OPEN",
      result: { side, asset, unit: currency },
    });
    await expect(receipt).toContainText("Pending");
    await expect(receipt.getByText(asset + " / " + currency, { exact: true })).toBeVisible();
  }
  await pair.selectOption("HSK/USD");
  await expect(pair).toHaveValue("HSK/USD");
  await expect(pair.locator("option:checked")).toHaveText("HSK / USD");
  await expect(page.getByLabel("HSK quantity", { exact: true })).toBeVisible();
});

test("institutional limit orders share one book, partially cross, persist and cancel", async ({
  page,
  browser,
}) => {
  await page.goto("/");
  const buyerContext = await browser.newContext({
    baseURL: new URL(page.url()).origin,
  });
  try {
    const buyer = await buyerContext.newPage();
    await buyer.goto("/");
    for (const [tab, side] of [[page, "Sell"], [buyer, "Buy"]]) {
      await openLocalInstitutional(tab);
      await selectInstitutionalPair(tab, side, "WETH/HKD");
    }
    const sellerReceipt = page
      .getByRole("region", { name: "Your orders" })
      .getByRole("listitem")
      .first();
    const buyerHistory = buyer.getByRole("region", { name: "Your orders" });
    const publicBook = await openLocalOrderBook(buyer);
    const bestAsk = publicBook.getByRole("row").filter({ hasText: "Best ask" });
    const refresh = publicBook.getByRole("button", { name: "Refresh order book" });
    async function expectPublicAsks(asks) {
      const depth = await buyer.request.get("/engine/institutional/orderbook", {
        params: { asset: "WETH", quoteCurrency: "HKD" },
      });
      expect(depth.ok()).toBe(true);
      expect(await depth.json()).toEqual({
        asset: "WETH",
        quoteCurrency: "HKD",
        bids: [],
        asks,
      });
    }

    await page.getByLabel("WETH quantity", { exact: true }).fill("1");
    await page.getByLabel(/^Minimum sale price/).fill("22000");
    const ask = await placeInstitutionalLimit(page);
    expect(ask).toMatchObject({
      status: "OPEN",
      remainingQuantity: "1",
      filledQuantity: "0",
      fills: [],
    });
    await expect(sellerReceipt).toContainText("Pending");
    await expect(buyerHistory.getByRole("listitem")).toHaveCount(0);
    await refresh.click();
    await expect(bestAsk.getByRole("cell", { name: "22000", exact: true })).toBeVisible();
    await expect(bestAsk.getByRole("cell", { name: "1", exact: true })).toBeVisible();
    await expectPublicAsks([{ price: "22000", quantity: "1" }]);

    await buyer.getByLabel("WETH quantity", { exact: true }).fill("0.8");
    await buyer.getByLabel(/^Maximum purchase price/).fill("22000");
    const firstBuy = await placeInstitutionalLimit(buyer);
    expect(firstBuy).toMatchObject({
      status: "FILLED",
      remainingQuantity: "0",
      filledQuantity: "0.8",
      fills: [{ price: "22000", quantity: "0.8", notional: "17600" }],
    });
    await expect(buyerHistory.getByRole("listitem").first().getByText("Matched", { exact: true })).toBeVisible();
    await expect(sellerReceipt).toContainText("Partially matched");
    await expect(sellerReceipt).toContainText("0.2 WETH");
    const limitPrice = sellerReceipt.getByText(/^Limit price/);
    await expect(limitPrice).toBeHidden();
    await sellerReceipt.getByText("Order details", { exact: true }).click();
    await expect(limitPrice).toBeVisible();
    await refresh.click();
    await expect(bestAsk.getByRole("cell", { name: "0.2", exact: true })).toBeVisible();
    await expectPublicAsks([{ price: "22000", quantity: "0.2" }]);

    await page.reload();
    await openLocalInstitutional(page);
    await selectInstitutionalPair(page, "Sell", "WETH/HKD");
    await expect(sellerReceipt).toContainText("Partially matched");
    await expect(sellerReceipt).toContainText("0.2 WETH");
    await buyer.getByLabel("WETH quantity", { exact: true }).fill("0.2");
    const remainingBuy = await placeInstitutionalLimit(buyer);
    expect(remainingBuy).toMatchObject({
      status: "FILLED",
      remainingQuantity: "0",
      filledQuantity: "0.2",
      fills: [{ price: "22000", quantity: "0.2", notional: "4400" }],
    });
    await expect(sellerReceipt.getByText("Matched", { exact: true })).toBeVisible();
    await refresh.click();
    await expect(publicBook.getByText("No open orders", { exact: true })).toBeVisible();

    await page.getByLabel("WETH quantity", { exact: true }).fill("0.3");
    await page.getByLabel(/^Minimum sale price/).fill("22000");
    await placeInstitutionalLimit(page);
    await expectPublicAsks([{ price: "22000", quantity: "0.3" }]);
    await expect(buyerHistory.getByRole("button", { name: "Cancel order" })).toHaveCount(0);
    await sellerReceipt.getByRole("button", { name: "Cancel order" }).click();
    await expect(sellerReceipt.getByText("Cancelled", { exact: true })).toBeVisible();
    await expectPublicAsks([]);
    if (process.env.HSK_CAPTURE)
      await page.screenshot({
        animations: "disabled",
        path: path.resolve(__dirname, "../../.runtime/reports/preorders.png"),
      });
  } finally {
    await buyerContext.close();
  }
});

test("BTC/USD uses official price and quantity units for shared orders", async ({
  page,
  browser,
}) => {
  const asset = "BTC";
  const quantity = "0.0002";
  const price = "60000.01";
  const notional = "12.000002";
  await page.goto("/");
  await openLocalInstitutional(page, "BTC/USD");
  await selectInstitutionalPair(page, "Sell", "BTC/USD");
  await expect(page.getByText("Price tick", { exact: true })).toBeHidden();
  await expect(page.getByText("Minimum order value", { exact: true })).toBeHidden();
  await expect(page.getByRole("region", { name: "Institutional order book" })).toBeHidden();
  const history = page.getByRole("region", { name: "Your orders" });
  const sellerQuantity = page.getByLabel("BTC quantity", { exact: true });
  const sellerPrice = page.getByLabel(/^Minimum sale price/);
  const place = page.getByRole("button", { name: "Place order", exact: true });
  await sellerQuantity.fill(quantity);
  await sellerPrice.fill("60000.001");
  await place.click();
  await expect(page.getByRole("alert")).toHaveText(
    "Enter a price in increments of 0.01 USD.",
  );
  await expect(history.getByRole("listitem")).toHaveCount(0);
  await sellerQuantity.fill("0.0001");
  await sellerPrice.fill(price);
  await place.click();
  await expect(page.getByRole("alert")).toHaveText(
    "Order value must be between 10 and 400000 USD.",
  );
  await expect(history.getByRole("listitem")).toHaveCount(0);
  await sellerQuantity.fill(quantity);
  const ask = await placeInstitutionalLimit(page);
  expect(ask).toMatchObject({
    status: "OPEN",
    limitPrice: price,
    result: { side: "Sell", asset, unit: "USD", amount: Number(quantity) },
    remainingQuantity: quantity,
    filledQuantity: "0",
  });
  const sellerReceipt = history.getByRole("listitem").first();
  await expect(sellerReceipt.getByText("Pending", { exact: true })).toBeVisible();
  const limitBook = await openLocalOrderBook(page);
  const bestAsk = limitBook.getByRole("row").filter({ hasText: "Best ask" });
  await expect(bestAsk.getByRole("cell", { name: price, exact: true })).toBeVisible();
  await expect(bestAsk.getByRole("cell", { name: quantity, exact: true })).toBeVisible();

  const buyerContext = await browser.newContext({
    baseURL: new URL(page.url()).origin,
  });
  try {
    const buyer = await buyerContext.newPage();
    await buyer.goto("/");
    await openLocalInstitutional(buyer, "BTC/USD");
    await selectInstitutionalPair(buyer, "Buy", "BTC/USD");
    await buyer.getByLabel("BTC quantity", { exact: true }).fill(quantity);
    await buyer.getByLabel(/^Maximum purchase price/).fill(price);
    const fill = await placeInstitutionalLimit(buyer);
    expect(fill).toMatchObject({
      status: "FILLED",
      remainingQuantity: "0",
      filledQuantity: quantity,
      fills: [{ price, quantity, notional }],
    });
    await expect(sellerReceipt.getByText("Matched", { exact: true })).toBeVisible();
  } finally {
    await buyerContext.close();
  }
});

for (const market of ["Retail"]) {
  test(
    market + " calculates the edited limit price only on Get quote",
    async ({ page }) => {
      await page.goto("/");
      await page.getByRole("button", { name: "Market", exact: true }).click();
      if (market === "Institutional") {
        await page.getByRole("button", { name: market, exact: true }).click();
        await selectInstitutionalPair(page, "Sell", "USD/HKD");
      }
      const saving = page.locator(".saving");
      const trade = page.getByRole("button", { name: "Get quote" });
      const rate = page.getByLabel("Minimum sale price", { exact: false });
      await expect(
        page.getByRole("region", { name: "Backend execution" }),
      ).toHaveCount(0);
      if (market === "Retail") {
        await expect(rate).toHaveValue("");
        expect(await rate.getAttribute("placeholder")).toBeNull();
      }
      const prices = market === "Retail" ? ["0.079", "1"] : ["7.79", "8"];
      let requests = 0;
      page.on("request", (request) => {
        if (
          request
            .url()
            .endsWith(
              market === "Retail" ? "/retail/preview" : "/institutional/route",
            )
        )
          requests++;
      });
      await rate.fill(prices[0]);
      await page.waitForTimeout(350);
      await expect(saving).toHaveText("—");
      expect(requests).toBe(0);
      await trade.click();
      await expect(saving).toHaveText(/^\+/);
      const first = await saving.textContent();
      await rate.fill(prices[1]);
      await page.waitForTimeout(350);
      await expect(saving).toHaveText(first);
      expect(requests).toBe(1);
      await trade.click();
      await expect(page.getByRole("status", { name: "Execution status" })).toHaveText(
        "Original route priced",
      );
      await expect(saving).toHaveText("0");
      await expect(
        page.getByRole("heading", { name: "Original route estimate" }),
      ).toBeVisible();
      expect(requests).toBe(2);
    },
  );
}

test("institutional receipt keeps the chosen expiry in hours", async ({ page }) => {
  await page.goto("/");
  await openLocalInstitutional(page);
  const expiryInput = page.getByLabel("Expiry (hours)");
  await expect(expiryInput).toBeHidden();
  await page.locator("summary").filter({ hasText: /^Expiry$/ }).click();
  await expiryInput.fill("24");
  const before = Math.floor(Date.now() / 1000);
  const { expiry } = await placeInstitutionalLimit(page);
  expect(expiry).toBeGreaterThanOrEqual(before + 86400);
  expect(expiry).toBeLessThanOrEqual(Math.floor(Date.now() / 1000) + 86400);
});


test("HSK/USD is the default institutional pair and fills shared orders locally", async ({ page, browser }) => {
  let spotRequests = 0;
  await page.route("**/engine/institutional/hsk-usd**", (route) => {
    spotRequests++;
    return route.fulfill({ status: 503, json: { detail: "Market unavailable" } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Institutional", exact: true }).click();
  await expect(page.getByLabel("Trading pair", { exact: true })).toHaveValue("HSK/USD");
  await expect(page.getByRole("heading", { name: "HSK / USD", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /^(Market|Limit|Get quote)$/ })).toHaveCount(0);
  await selectInstitutionalPair(page, "Sell", "HSK/USD");
  await page.getByLabel("HSK quantity", { exact: true }).fill("500");
  await page.getByLabel(/^Minimum sale price/).fill("0.05270");
  const submitted = await placeInstitutionalLimit(page);
  expect(submitted).toMatchObject({ status: "OPEN", remainingQuantity: "500", limitPrice: "0.0527" });
  const receipt = page.getByRole("region", { name: "Your orders" }).getByRole("listitem").first();
  await expect(receipt.getByText("Pending", { exact: true })).toBeVisible();
  await expect(receipt.getByText("Sell 500 HSK", { exact: true })).toBeVisible();

  const buyerContext = await browser.newContext({ baseURL: new URL(page.url()).origin });
  try {
    const buyer = await buyerContext.newPage();
    await buyer.goto("/");
    await openLocalInstitutional(buyer, "HSK/USD");
    await selectInstitutionalPair(buyer, "Buy", "HSK/USD");
    await buyer.getByLabel("HSK quantity", { exact: true }).fill("500");
    await buyer.getByLabel(/^Maximum purchase price/).fill("0.05270");
    const fill = await placeInstitutionalLimit(buyer);
    expect(fill).toMatchObject({
      status: "FILLED",
      filledQuantity: "500",
      remainingQuantity: "0",
      fills: [{ price: "0.0527", quantity: "500", notional: "26.35" }],
    });
    await expect(receipt.getByText("Matched", { exact: true })).toBeVisible();
    await expect(receipt.getByRole("button", { name: "Cancel order" })).toHaveCount(0);
    expect(spotRequests).toBe(0);
  } finally {
    await buyerContext.close();
  }
});

test("read-only institutional trading quotes the exchange without a book or order controls", async ({ page }) => {
  await page.route("**/engine/agent/status", (route) =>
    route.fulfill({ json: { mode: "READ_ONLY" } }),
  );
  const snapshot = {
    symbol: "HSKUSD",
    asset: "HSK",
    currency: "USD",
    venue: "HashKey Exchange Hong Kong",
    professionalOnly: true,
    timestamp: Date.now(),
    status: "TRADING",
    quantityStep: "0.01",
    priceTick: "0.00001",
    minQuantity: "50",
    minMarketQuantity: "50",
    minNotional: "10",
    minMarketNotional: "10",
    bids: [{ price: "0.05240", quantity: "2000" }],
    asks: [{ price: "0.05270", quantity: "1000" }],
  };
  let marketDataAvailable = false;
  await page.route("**/engine/institutional/hsk-usd", (route) =>
    marketDataAvailable
      ? route.fulfill({ json: snapshot })
      : route.fulfill({ status: 503, json: { detail: "Market unavailable" } }),
  );
  const requests = [];
  await page.route("**/engine/institutional/hsk-usd/quote", async route => {
    const terms = route.request().postDataJSON();
    requests.push(terms);
    await route.fulfill({ json: {
      ...terms,
      filledQuantity: "500",
      remainingQuantity: "0",
      grossAmount: "26.35",
      averagePrice: "0.0527",
      status: "FULL",
      levels: [{ price: "0.05270", quantity: "500", notional: "26.35" }],
      timestamp: snapshot.timestamp,
    } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Institutional", exact: true }).click();
  await expect(page.getByLabel("Trading pair", { exact: true })).toHaveValue("HSK/USD");
  await expect(page.getByText(/professional investor/i).first()).toBeVisible();
  await expect(page.getByRole("button", { name: /^(Market|Limit|Place order|Submit trade)$/ })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Your orders" })).toHaveCount(0);
  await expect(page.getByText("Market data unavailable.", { exact: true })).toBeVisible();
  marketDataAvailable = true;
  const retryMarketData = page.getByRole("button", { name: "Retry market data", exact: true });
  await retryMarketData.click();
  await expect(page.getByRole("button", { name: "Get quote", exact: true })).toBeEnabled();
  await expect(retryMarketData).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Trade result", exact: true })).toHaveCount(0);

  await page.getByRole("button", { name: "Buy", exact: true }).click();
  await page.getByLabel("HSK quantity", { exact: true }).fill("500");
  await page.getByRole("button", { name: "Get quote", exact: true }).click();
  const marketQuote = await expectSpotQuoteWithoutDepth(page);
  await expect(marketQuote.getByText("26.35 USD", { exact: true })).toBeVisible();
  await expect(marketQuote.getByText("Full quantity available", { exact: true })).toBeVisible();
  expect(requests).toEqual([{ side: "Buy", quantity: "500" }]);
});

test("the retail Order action guides a wallet-free browser to the local RPC", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(window, "ethereum", { value: undefined }));
  await page.route("**/engine/agent/status", (route) => route.fulfill({ json: { mode: "FORK" } }));
  await page.route("**/engine/integration/fork", (route) => route.fulfill({ json: { chainId: 31337, rpcPort: 8756 } }));
  const submissions = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/engine/orders")) submissions.push(request);
  });

  await page.goto("/");
  const assistant = page.getByRole("complementary", { name: "Order assistant" });
  await expect(assistant).toBeVisible();
  await page.getByRole("button", { name: "Order", exact: true }).click();
  await expect(page.getByRole("status", { name: "Execution status" })).toHaveText("Wallet setup required");
  await expect(assistant.getByText(/Connect an EVM wallet under Local wallet setup/)).toBeVisible();
  await page.getByText("Local wallet setup", { exact: true }).click();
  await expect(page.getByText(/RPC http:\/\/127\.0\.0\.1:8756/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Preview route" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Sign & execute" })).toHaveCount(0);
  expect(submissions).toHaveLength(0);
});

test("a wallet on a different fork with the same chain ID gets the correct RPC", async ({ page }) => {
  const owner = "0x1111111111111111111111111111111111111111";
  await page.addInitScript((account) => Object.defineProperty(window, "ethereum", { value: {
    request: async ({ method }) => {
      if (method === "eth_chainId") return "0x7a69";
      if (method === "eth_requestAccounts" || method === "eth_accounts") return [account];
      if (method === "eth_getCode") return "0x";
      throw new Error("Unexpected wallet request " + method);
    },
  } }), owner);
  await page.route("**/engine/agent/status", (route) => route.fulfill({ json: { mode: "FORK" } }));
  await page.route("**/engine/integration/fork", (route) => route.fulfill({ json: {
    chainId: 31337, rpcPort: 8757, contract: owner, operator: owner,
    anchor: "0x8e9ec7357cca666d04911b91bb3f5cf0292a7b4e5150a4e6febe30daa1280bda",
    codeHash: "0x" + "b".repeat(64),
  } }));
  await page.route("**/engine/orders/settlement-typed-data", (route) => route.fulfill({ json: {} }));

  await page.goto("/");
  await page.getByRole("button", { name: "Order", exact: true }).click();
  await expect(page.getByRole("status", { name: "Execution status" })).toHaveText("Wallet setup required");
  const assistant = page.getByRole("complementary", { name: "Order assistant" });
  await expect(assistant.getByText("Your wallet is using a different fork. Set chain 31337 RPC to http://127.0.0.1:8757.")).toBeVisible();
});
