const { createRequire } = require("node:module");
const path = require("node:path");
const local = createRequire(path.resolve(__dirname, "../../frontend/package.json"));
const { test, expect } = local("@playwright/test");

async function send(assistant, text) {
  await assistant.getByRole("textbox", { name: /^Ask about your order/ }).fill(text);
  await assistant.getByRole("button", { name: "Send", exact: true }).click();
}

test("retail order chat requires conflict resolution before changing the signed quantity", async ({ page }) => {
  await page.goto("/");
  const ticket = page.getByRole("region", { name: "Retail pre-order" });
  const amount = ticket.getByLabel("Quantity (WHSK)", { exact: true });
  await expect(amount).toHaveValue("1000");
  const assistant = page.getByRole("complementary", { name: "Order assistant" });
  await expect(assistant.getByRole("region", { name: "Live order status" })).toHaveCount(0);
  await expect(assistant.getByRole("button", { name: /^(Order status|Wallet balance|Funding goal|Pool status)$/ })).toHaveCount(0);
  await send(assistant, "위험 성향을 높여");
  await expect(assistant.getByText(/Not applied/)).toBeVisible();
  await expect(amount).toHaveValue("1000");
  await send(assistant, "수수료 비싸면 기다려");
  await expect(assistant.getByText(/최대 수수료/)).toBeVisible();
  await send(assistant, "831개로");
  const confirm = assistant.getByRole("button", { name: "Confirm selected changes" });
  await expect(confirm).toBeDisabled();
  await assistant.getByRole("radio", { name: "Keep current" }).check();
  await expect(confirm).toBeDisabled();
  await assistant.getByRole("radio", { name: "Use proposal" }).check();
  await expect(amount).toHaveValue("1000");
  await confirm.click();
  await expect(amount).toHaveValue("831");
  await ticket.getByRole("button", { name: "Review order", exact: true }).click();
  const [submitted] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/engine/orders") && response.request().method() === "POST"),
    ticket.getByRole("button", { name: "Sign & place order" }).click(),
  ]);
  expect(submitted.ok()).toBe(true);
  expect(submitted.request().postDataJSON().order.fixedAmount).toBe("831000000000000000000");
  await send(assistant, "왜 아직 안 됐어?");
  await expect(assistant.getByRole("region", { name: "Live order status" }).getByRole("status")).toHaveText("OPEN");
  await expect(assistant.locator(".assistant-thread").getByText(/대기 중입니다/)).toBeVisible();
  await expect(assistant.getByRole("region", { name: "Live order status" }).getByText("Last matching scan", { exact: true })).toBeVisible();
  await send(assistant, "지갑 잔액 알려줘");
  await expect(assistant.getByText("WHSK balance", { exact: true })).toBeVisible();
  await expect(assistant.getByText("MOCK", { exact: true })).toBeVisible();
  await send(assistant, "목표 100,001 USDT까지 얼마 필요해?");
  await expect(assistant.getByText("Shortfall (USDT)", { exact: true })).toBeVisible();
  await expect(assistant.getByText("1", { exact: true })).toBeVisible();
});

test("institutional order chat marks a loosened price and uses it in the submitted order", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Institutional", exact: true }).click();
  await page.getByLabel("Trading pair", { exact: true }).selectOption("ETH/HKD");
  const ticket = page.getByRole("region", { name: "Order entry" });
  await ticket.getByRole("button", { name: "Sell", exact: true }).click();
  const price = ticket.getByLabel(/^Minimum sale price/);
  await price.fill("32000");
  await ticket.getByLabel("ETH quantity", { exact: true }).fill("0.0321");
  const assistant = page.getByRole("complementary", { name: "Order assistant" });
  await expect(assistant.getByRole("region", { name: "Live order status" })).toHaveCount(0);
  await expect(assistant.getByRole("button", { name: /^(Order status|Wallet balance|Funding goal|Pool status)$/ })).toHaveCount(0);
  await send(assistant, "지정가를 31000으로");
  await expect(assistant.getByText("Looser limit", { exact: true })).toBeVisible();
  await expect(price).toHaveValue("32000");
  await assistant.getByRole("radio", { name: "Use proposal" }).check();
  await assistant.getByRole("button", { name: "Confirm selected changes" }).click();
  await expect(price).toHaveValue("31000");
  const [submitted] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/institutional/preorders") && response.request().method() === "POST"),
    ticket.getByRole("button", { name: "Place order", exact: true }).click(),
  ]);
  expect(submitted.ok()).toBe(true);
  const receipt = await submitted.json();
  expect(receipt.limitPrice).toBe("31000");
  expect(receipt.remainingQuantity).toBe("0.0321");
  await send(assistant, "왜 아직 안 됐어?");
  await expect(assistant.getByRole("region", { name: "Live order status" }).getByRole("status")).toHaveText("OPEN");
  await expect(assistant.locator(".assistant-thread").getByText(/대기 중입니다/)).toBeVisible();
  const chatRequests = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/engine/agent/order-chat")) chatRequests.push(request);
  });
  const history = page.getByRole("region", { name: "Your orders" });
  await history.getByRole("button", { name: "Cancel order" }).click();
  const live = assistant.getByRole("region", { name: "Live order status" });
  await expect(live.getByRole("status")).toHaveText("CANCELLED");
  await expect(live.getByText("Recent order updates")).toBeVisible();
  expect(chatRequests).toHaveLength(0);
});

test("chat supports follow-ups, new conversations and stopping a pending reply", async ({ page }) => {
  await page.goto("/");
  const assistant = page.getByRole("complementary", { name: "Order assistant" });
  await send(assistant, "목표까지 얼마나 더 필요해?");
  await expect(assistant.getByText("목표 금액을 USDT로 알려 주세요.")).toBeVisible();
  await send(assistant, "100,001 USDT");
  await expect(assistant.getByText("Shortfall (USDT)", { exact: true })).toBeVisible();
  await send(assistant, "그럼 지금은?");
  await expect(assistant.getByText("Shortfall (USDT)", { exact: true })).toHaveCount(2);
  await expect(assistant.getByRole("button", { name: "Copy reply", exact: true })).toHaveCount(0);
  await assistant.getByRole("button", { name: "New chat", exact: true }).click();
  await expect(assistant.getByText("Shortfall (USDT)", { exact: true })).toHaveCount(0);
  await expect(assistant.getByRole("textbox")).toHaveValue("");

  let release;
  const held = new Promise((resolve) => { release = resolve; });
  await page.route("**/engine/agent/order-chat", async (route) => {
    await held;
    await route.fulfill({ json: { proposals: {}, comparison: {}, explanation: "Late reply" } }).catch(() => {});
  });
  const request = page.waitForRequest("**/engine/agent/order-chat");
  await send(assistant, "지갑 잔액 다시 알려줘");
  expect((await request).postDataJSON()).not.toHaveProperty("continuation");
  await expect(assistant.getByRole("status").filter({ hasText: "Checking…" })).toBeVisible();
  await assistant.getByRole("button", { name: "Stop response", exact: true }).click();
  release();
  await expect(assistant.getByRole("textbox")).toHaveValue("지갑 잔액 다시 알려줘");
  await expect(assistant.getByText("Late reply", { exact: true })).toHaveCount(0);
});

test("the retail assistant refreshes the pool while collapsed and can explain it", async ({ page }) => {
  await page.clock.install({ time: new Date("2026-12-02T09:00:00Z") });
  let reads = 0;
  await page.route("**/engine/agent/pool-monitor", (route) => {
    reads += 1;
    return route.fulfill({ json: {
      state: reads <= 2 ? "AVAILABLE" : "UNAVAILABLE",
      source: "HashKey Chain mainnet",
      block: reads <= 2 ? String(30592078 + reads) : null,
      observedAt: reads <= 2 ? 1796201998 + 15 * (reads - 1) : null,
      checkedAt: 1796202000 + 15 * (reads - 1),
      explanation: reads <= 2 ? "Mainnet pool snapshot" : "No pool snapshot available",
      facts: reads <= 2 ? { "Active liquidity": String(100 * reads) } : {},
    } });
  });
  await page.route("**/engine/agent/order-chat", (route) => {
    expect(route.request().postDataJSON().text).toContain("WHSK/USDT 풀");
    return route.fulfill({ json: {
      explanation: "The pool has active liquidity available for swaps.",
      facts: { "Pool": "WHSK / USDT" },
      proposals: {},
      comparison: {},
      continuation: { topic: "pool" },
    } });
  });

  await page.goto("/");
  const assistant = page.getByRole("complementary", { name: "Order assistant" });
  const pool = assistant.locator("details.assistant-pool");
  const toggle = pool.getByText("HashKey Chain pool", { exact: true });
  await expect(toggle).toBeVisible();
  await expect(pool).toHaveJSProperty("open", false);
  await expect.poll(() => reads).toBe(1);
  await expect(pool.getByText("100", { exact: true })).toBeHidden();
  await toggle.focus();
  await toggle.press("Enter");
  await expect(pool).toHaveJSProperty("open", true);
  await expect(pool.getByText("100", { exact: true })).toBeVisible();
  await expect(pool.getByText("HashKey Chain mainnet · Block 30592079")).toBeVisible();
  await expect(pool.locator("time").first()).toHaveAttribute("datetime", "2026-12-02T08:59:58.000Z");
  await expect(pool.locator("time").last()).toHaveAttribute("datetime", "2026-12-02T09:00:00.000Z");
  await toggle.click();
  await expect(pool).toHaveJSProperty("open", false);
  await page.clock.fastForward(15_000);
  await expect.poll(() => reads).toBe(2);
  await expect(pool.getByText("200", { exact: true })).toBeHidden();
  await toggle.click();
  await expect(pool.getByText("200", { exact: true })).toBeVisible();
  await expect(pool.getByText("HashKey Chain mainnet · Block 30592080")).toBeVisible();

  await send(assistant, "HashKey Chain WHSK/USDT 풀 상태를 설명해 줘.");
  await expect(assistant.getByText("The pool has active liquidity available for swaps.")).toBeVisible();
  await expect(assistant.getByRole("button", { name: "Copy reply", exact: true })).toHaveCount(0);
  await page.clock.fastForward(15_000);
  await expect(pool.getByRole("status")).toHaveText("Pool data unavailable");
  await expect(pool.getByText("200", { exact: true })).toHaveCount(0);
});
