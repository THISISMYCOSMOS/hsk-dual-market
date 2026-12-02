const { createRequire } = require("node:module");
const path = require("node:path");
const local = createRequire(path.resolve(__dirname, "../../frontend/package.json"));
const { test, expect } = local("@playwright/test");

async function send(dialog, text) {
  await dialog.getByRole("textbox", { name: "Message", exact: true }).fill(text);
  await dialog.getByRole("button", { name: "Send", exact: true }).click();
}

test("retail order chat requires conflict resolution before changing the signed quantity", async ({ page }) => {
  await page.goto("/");
  const ticket = page.getByRole("region", { name: "Retail pre-order" });
  const amount = ticket.getByLabel("Quantity (WHSK)", { exact: true });
  await expect(amount).toHaveValue("1000");
  await ticket.getByRole("button", { name: "Open order chat" }).click();
  const dialog = page.getByRole("dialog", { name: "Order chat" });
  await send(dialog, "위험 성향을 높여");
  await expect(dialog.getByText(/Not applied/)).toBeVisible();
  await expect(amount).toHaveValue("1000");
  await send(dialog, "수수료 비싸면 기다려");
  await expect(dialog.getByText(/최대 수수료/)).toBeVisible();
  await send(dialog, "831개로");
  const confirm = dialog.getByRole("button", { name: "Confirm selected changes" });
  await expect(confirm).toBeDisabled();
  await dialog.getByRole("radio", { name: "Keep current" }).check();
  await expect(confirm).toBeDisabled();
  await dialog.getByRole("radio", { name: "Use proposal" }).check();
  await expect(amount).toHaveValue("1000");
  await confirm.click();
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await expect(amount).toHaveValue("831");
  await ticket.getByRole("button", { name: "Review order", exact: true }).click();
  const [submitted] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/engine/orders") && response.request().method() === "POST"),
    ticket.getByRole("button", { name: "Sign & place order" }).click(),
  ]);
  expect(submitted.ok()).toBe(true);
  expect(submitted.request().postDataJSON().order.fixedAmount).toBe("831000000000000000000");
  await ticket.getByRole("button", { name: "Open order chat" }).click();
  await send(dialog, "왜 아직 안 됐어?");
  await expect(dialog.getByText(/대기 중입니다/)).toBeVisible();
  await expect(dialog.getByText("Last matching scan", { exact: true })).toBeVisible();
  await send(dialog, "지갑 잔액 알려줘");
  await expect(dialog.getByText("WHSK balance", { exact: true })).toBeVisible();
  await expect(dialog.getByText("MOCK", { exact: true })).toBeVisible();
  await send(dialog, "목표 100,001 USDT까지 얼마 필요해?");
  await expect(dialog.getByText("Shortfall (USDT)", { exact: true })).toBeVisible();
  await expect(dialog.getByText("1", { exact: true })).toBeVisible();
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
  await ticket.getByRole("button", { name: "Open order chat" }).click();
  const dialog = page.getByRole("dialog", { name: "Order chat" });
  await send(dialog, "지정가를 31000으로");
  await expect(dialog.getByText("Looser limit", { exact: true })).toBeVisible();
  await expect(price).toHaveValue("32000");
  await dialog.getByRole("radio", { name: "Use proposal" }).check();
  await dialog.getByRole("button", { name: "Confirm selected changes" }).click();
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await expect(price).toHaveValue("31000");
  const [submitted] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/institutional/preorders") && response.request().method() === "POST"),
    ticket.getByRole("button", { name: "Place order", exact: true }).click(),
  ]);
  expect(submitted.ok()).toBe(true);
  const receipt = await submitted.json();
  expect(receipt.limitPrice).toBe("31000");
  expect(receipt.remainingQuantity).toBe("0.0321");
  await ticket.getByRole("button", { name: "Open order chat" }).click();
  await send(dialog, "왜 아직 안 됐어?");
  await expect(dialog.getByText(/대기 중입니다/)).toBeVisible();
});
