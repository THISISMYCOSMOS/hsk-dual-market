const { createRequire } = require("node:module");
const path = require("node:path");
const local = createRequire(
  path.resolve(__dirname, "../../frontend/package.json"),
);
const { test, expect } = local("@playwright/test");

async function selectFxSale(page) {
  await page.getByLabel("Trading asset").selectOption("USD");
  await page.getByRole("button", { name: "Sell", exact: true }).click();
}

test("16:9 retail replay, institution envelope and execution split", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto("/");
  await page.getByRole("button", { name: "Quote preview", exact: true }).click();
  await page.getByRole("button", { name: "Auto Trade" }).click();
  await expect(page.locator(".saving")).toHaveText("+0.38842");
  const switcher = page.getByRole("group", { name: "Order side", exact: true });
  await switcher.getByRole("button", { name: "Buy", exact: true }).click();
  await expect(
    switcher.getByRole("button", { name: "Buy", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".counter span")).toHaveText("Sell");
  await switcher.getByRole("button", { name: "Sell", exact: true }).click();
  await page.getByRole("button", { name: "Auto Trade" }).click();
  await expect(page.locator(".saving")).toHaveText("+0.38842");
  const costs = page.getByRole("group", { name: "Route costs" });
  await expect(costs).toContainText("Service / ops 0");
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
      path: path.resolve(__dirname, "../../docs/dual-market/retail.png"),
    });
  await page.getByRole("button", { name: "Details" }).click();
  await page.getByLabel("Market data").selectOption("replay");
  await page.getByLabel("Close details").click();
  await page.getByRole("button", { name: "Auto Trade" }).click();
  await expect(page.locator(".saving")).toHaveText("+0.28894");
  await expect(costs).toContainText("Itemized historical costs unavailable");
  await expect(page.getByText("+0.28894", { exact: true })).toBeVisible();
  await expect(page.getByText("+0.14258", { exact: true })).not.toBeVisible();
  await page
    .getByRole("button", { name: "Institutional", exact: true })
    .click();
  await selectFxSale(page);
  const traffic = [];
  page.on("request", (r) => {
    if (r.method() === "POST") traffic.push([r.url(), r.postData()]);
  });
  await page.getByRole("button", { name: "Place conditional order" }).click();
  const receipt = page
    .getByRole("region", { name: "Your conditional orders" })
    .locator("li")
    .first();
  await expect(receipt).toContainText("Filled");
  await expect(receipt).toContainText("17.85 HKD");
  expect(
    traffic.some(
      ([url, body]) =>
        url.endsWith("/institutional/preorders") &&
        Object.keys(JSON.parse(body)).join() === "ciphertext",
    ),
  ).toBe(true);
});

test("no alternate buyer, permissions, new draft and mobile viewport", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "Quote preview", exact: true }).click();
  await page.getByRole("button", { name: "Details" }).click();
  await page.getByLabel("Market data").selectOption("simulation");
  await page.getByLabel("Demo scenario").selectOption("empty");
  await page.getByLabel("Order draft").fill("Buy 800 WHSK");
  await page.getByRole("button", { name: "Apply draft" }).click();
  await expect(page.getByLabel("WHSK quantity")).toHaveValue("800");
  await expect(
    page.getByRole("button", { name: "Buy", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Auto Trade" }).click();
  await expect(page.getByRole("status")).toHaveText("Original route priced");
  await expect(page.locator(".saving")).toHaveText("0");
  await expect(
    page.getByRole("heading", { name: "Original route estimate" }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});

test("rotating demo books keep a priced estimate visible during each simulation", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Quote preview", exact: true }).click();
  const saving = page.locator(".saving");
  const trade = page.getByRole("button", { name: "Auto Trade" });
  for (const [market, expected] of [
    ["Retail", ["+0.38842", "+0.29114", "+0.48575", "+0.35599", "+0.64805"]],
  ]) {
    await page.getByRole("button", { name: market, exact: true }).click();
    if (market === "Institutional") await selectFxSale(page);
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
      await expect(page.getByRole("status")).toHaveText("Route Found");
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

test("retail search waits one second and displays the combined net estimate", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Quote preview", exact: true }).click();
  await page.getByRole("button", { name: "Buy", exact: true }).click();
  await expect(page.locator(".saving")).toHaveText("—");
  const start = Date.now();
  await page.getByRole("button", { name: "Auto Trade" }).click();
  await expect(page.getByRole("button", { name: "Searching…" })).toBeDisabled();
  await expect(page.getByRole("status")).toHaveText("Route Found");
  await expect(page.locator(".saving")).toHaveText("+0.38889");
  expect(Date.now() - start).toBeGreaterThanOrEqual(1000);
});

test("token and fiat selection prices both directions in the selected currency", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto("/");
  await page.getByRole("button", { name: "Quote preview", exact: true }).click();
  await page
    .getByRole("button", { name: "Institutional", exact: true })
    .click();
  await expect(page.getByLabel("Trading asset")).toHaveValue("WETH");
  await expect(page.getByLabel("Settlement currency")).toHaveValue("USD");
  for (const asset of ["WETH", "WBTC", "WHSK"]) {
    await page.getByLabel("Trading asset").selectOption(asset);
    for (const currency of ["USD", "HKD"]) {
      await page.getByLabel("Settlement currency").selectOption(currency);
      await page
        .getByRole("button", { name: "Place conditional order" })
        .click();
      const receipt = page
        .getByRole("region", { name: "Your conditional orders" })
        .locator("li")
        .first();
      await expect(receipt).toContainText("Filled");
      await expect(receipt).toContainText(currency + " / " + asset);
    }
  }
});

test("institutional conditional orders fill immediately, rest across reload, then fill on a quote change", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Quote preview", exact: true }).click();
  const open = async () => {
    await page
      .getByRole("button", { name: "Institutional", exact: true })
      .click();
    await expect(
      page.getByRole("heading", { name: "Conditional order", exact: true }),
    ).toBeVisible();
  };
  await open();
  const book = page.getByRole("region", { name: "Your conditional orders" });
  await page
    .getByRole("button", { name: "Place conditional order", exact: true })
    .click();
  await expect(book.locator("li").first()).toContainText("Filled");
  await page.getByLabel("Maximum purchase price").fill("3000");
  await page
    .getByRole("button", { name: "Place conditional order", exact: true })
    .click();
  await expect(book.locator("li").first()).toContainText("Pending");
  await page.reload();
  await open();
  await expect(book.locator("li")).toHaveCount(2);
  await expect(book.locator("li").first()).toContainText("Filled", {
    timeout: 35000,
  });
  await page.getByLabel("Maximum purchase price").fill("1000");
  await page
    .getByRole("button", { name: "Place conditional order", exact: true })
    .click();
  await expect(book.locator("li").first()).toContainText("Pending");
  if (process.env.HSK_CAPTURE)
    await page.screenshot({
      animations: "disabled",
      path: path.resolve(__dirname, "../../docs/dual-market/preorders.png"),
    });
});

for (const market of ["Retail"]) {
  test(
    market + " calculates the edited limit price only on Auto Trade",
    async ({ page }) => {
      await page.goto("/");
  await page.getByRole("button", { name: "Quote preview", exact: true }).click();
      if (market === "Institutional") {
        await page.getByRole("button", { name: market, exact: true }).click();
        await selectFxSale(page);
      }
      const saving = page.locator(".saving");
      const trade = page.getByRole("button", { name: "Auto Trade" });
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
      await expect(page.getByRole("status")).toHaveText(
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

test("institutional proposal case shows the route comparison and residual split", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto("/");
  await page.getByRole("button", { name: "Institutional", exact: true }).click();
  const book = page.getByRole("region", { name: "Your conditional orders" });
  for (const [scenario, expected] of [
    [
      "proposal",
      [
        "B + C998,600 USD · Selected",
        "B + D997,800 USD",
        "D996,000 USD",
        "E995,000 USD",
      ],
    ],
    [
      "proposal-residual",
      ["B + C + D998,200 USD · Selected", "B + C + E998,000 USD"],
    ],
  ]) {
    await page.getByRole("button", { name: "Details" }).click();
    await page.getByLabel("Demo scenario").selectOption(scenario);
    await page.getByLabel("Close details").click();
    await expect(page.getByLabel("Trading asset")).toHaveValue("X");
    await expect(page.getByLabel("X quantity")).toHaveValue("10,000");
    await page.getByRole("button", { name: "Place conditional order" }).click();
    const receipt = book.locator("li").first();
    await expect(receipt).toContainText("Filled");
    const comparison = receipt.getByRole("group", { name: "Route comparison" });
    await expect(comparison.locator(".route-row")).toHaveText(expected);
    await expect(comparison).toContainText(
      "Virtual quotes, before costs. Not real institutional results.",
    );
    if (scenario === "proposal")
      await expect(comparison).toContainText("Extra vs D alone · +2,600 USD");
    else
      await expect(comparison).toContainText(
        "Direct 8,000 X · Market maker 2,000 X · External request 2,000 of 10,000 (−80%)",
      );
  }
  if (process.env.HSK_CAPTURE)
    await page.screenshot({
      animations: "disabled",
      path: path.resolve(__dirname, "../../docs/dual-market/institution-proposal.png"),
    });
});

test("institutional receipt keeps the chosen expiry in hours", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Institutional", exact: true }).click();
  await page.getByLabel("Expiry (hours)").fill("24");
  const before = Math.floor(Date.now() / 1000);
  const result = page.waitForResponse(r => r.url().endsWith("/institutional/preorders") && r.request().method() === "POST");
  await page.getByRole("button", { name: "Place conditional order" }).click();
  const expiry = (await (await result).json()).expiry;
  expect(expiry).toBeGreaterThanOrEqual(before + 86400);
  expect(expiry).toBeLessThanOrEqual(Math.floor(Date.now() / 1000) + 86400);
});
