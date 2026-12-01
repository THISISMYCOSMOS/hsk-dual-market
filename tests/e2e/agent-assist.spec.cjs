const { createRequire } = require("node:module");
const { resolve } = require("node:path");
const fromFrontend = createRequire(
  resolve(__dirname, "../../frontend/package.json"),
);
const { test, expect } = fromFrontend("@playwright/test");
const { privateKeyToAccount, generatePrivateKey } =
  fromFrontend("viem/accounts");
const { hashTypedData } = fromFrontend("viem");

const intentCalls = (page) =>
  page.waitForResponse(
    (r) => r.url().endsWith("/engine/agent/intent") && r.request().method() === "POST",
  );

async function openRetailForm(page) {
  await page.goto("/");
  await page.getByRole("button", { name: "Quote preview", exact: true }).click();
  await page.getByRole("button", { name: "Conditional order", exact: true }).click();
  const form = page.getByRole("region", { name: "Retail pre-order" });
  await expect(form).toContainText("Demo account");
  return form;
}

async function draft(page, sentence) {
  await page.getByRole("button", { name: "문장으로 입력" }).click();
  const answer = intentCalls(page);
  await page.getByLabel("주문 문장").fill(sentence);
  await page.getByRole("button", { name: "초안 만들기" }).click();
  return (await answer).json();
}

test("문장으로 입력 fills the form through the rule path with no LLM server", async ({ page }) => {
  const form = await openRetailForm(page);
  await expect(form).not.toContainText(/[가-힣]/);
  const body = await draft(page, "WHSK 600개 매수, 0.082 USDT 이하, 3시간, 부분 체결도 허용");
  expect(body).toMatchObject({ source: "rule", llmCalls: 0, requiresConfirmation: true, flagged: [], inferred: [] });
  await expect(form.getByLabel("Side")).toHaveValue("BUY");
  await expect(form.getByLabel("Quantity (WHSK)")).toHaveValue("600");
  await expect(form.getByLabel("Limit price")).toHaveValue("0.082");
  await expect(form.getByLabel("Expiry (hours)")).toHaveValue("3");
  await expect(form.getByLabel("Allow partial fills")).toBeChecked();
  await expect(page.getByText("초안 출처 규칙", { exact: true })).toBeVisible();
  // The draft only fills the fields. Nothing is signed or placed until the user reviews and signs.
  await expect(form.getByRole("button", { name: "Sign & place order" })).toHaveCount(0);
  await form.getByRole("button", { name: "Review order" }).click();
  await expect(form).toContainText("Pay at most 49.2 USDT");
});

test("a sentence the rules misread keeps the rule result and is never signed", async ({ page }) => {
  const form = await openRetailForm(page);
  const body = await draft(page, "WHSK 1만 2천 개 매입 부탁드립니다. 단가 0.0765 USDT 이하");
  // Without any model the rule result is kept and nothing is invented. With a model the draft
  // must still list what to check.
  expect(body.requiresConfirmation).toBe(true);
  await expect(page.getByText(/^초안 출처 (규칙|Gemini|로컬)/)).toBeVisible();
  if (body.source === "rule") expect(body.fields.whskAmount).toBe("1");
  await expect(form.getByRole("button", { name: "Sign & place order" })).toHaveCount(0);
});

test("AI 설명 shows one line under an open and a finished order card", async ({ page, request }) => {
  const form = await openRetailForm(page);
  const history = page.getByRole("region", { name: "Your conditional orders" });
  await draft(page, "WHSK 5개 매수, 0.01 USDT 이하, 1시간");
  await form.getByRole("button", { name: "Review order" }).click();
  await form.getByRole("button", { name: "Sign & place order" }).click();
  await expect(form.getByRole("status")).toContainText("Order submitted.");
  const card = history.locator("li").first();
  await expect(card).toContainText("Pending");
  expect(await card.locator(".agent-line").count()).toBe(0);
  const answer = page.waitForResponse((r) => r.url().endsWith("/engine/agent/monitor"));
  await card.getByRole("button", { name: "AI 설명" }).click();
  const monitor = await (await answer).json();
  expect(monitor).toMatchObject({ action: "WAIT", allowed: ["WAIT"], source: "rule", llmCalls: 0, suggestionOnly: true });
  await expect(card.locator(".agent-line")).toHaveCount(1);
  await expect(card.locator(".agent-line")).toHaveText(/기다립니다\. · 규칙$/);

  // a finished order: a resting buyer signed through the API, then the page sells into it
  const maker = privateKeyToAccount(generatePrivateKey());
  const whsk = "0xb210d2120d57b758ee163cffb43e73728c471cf1";
  const usdt = "0xf1b50ed67a9e2cc94ad3c477779e2d4cbfff9029";
  const order = {
    maker: maker.address, tokenIn: usdt, tokenOut: whsk, kind: "EXACT_OUT",
    fixedAmount: (1000n * 10n ** 18n).toString(), limitAmount: "84000000",
    nonce: crypto.getRandomValues(new Uint32Array(1))[0].toString(),
    expiry: String(Math.floor(Date.now() / 1000) + 300), timing: "LIMIT",
    allowPartial: false, allowDex: false, allowFallback: false, priority: "SAVINGS",
    maxCost: "20000", minSaving: "1000",
  };
  const typed = await (await request.post("/engine/orders/typed-data", { data: order })).json();
  const placed = await request.post("/engine/orders", { data: { order, signature: await maker.signTypedData(typed) } });
  expect(placed.ok(), await placed.text()).toBeTruthy();
  expect((await placed.json()).orderId).toBe(hashTypedData(typed));
  await form.getByLabel("Side").selectOption("SELL");
  await form.getByLabel("Quantity (WHSK)").fill("1000");
  await form.getByLabel("Limit price").fill("0.079");
  await form.getByLabel("Expiry (hours)").fill("1");
  await form.getByRole("button", { name: "Review order" }).click();
  await form.getByRole("button", { name: "Sign & place order" }).click();
  const filled = history.locator("li").filter({ hasText: "Sell 1000 WHSK" }).first();
  await expect(filled).toContainText("Filled");
  const explained = page.waitForResponse((r) => r.url().endsWith("/engine/agent/explain"));
  await filled.getByRole("button", { name: "AI 설명" }).click();
  const explanation = await (await explained).json();
  expect(typeof explanation.text).toBe("string");
  await expect(filled.locator(".agent-line")).toHaveCount(1);
  await expect(filled.locator(".agent-line")).toHaveText(/ · (규칙|Gemini|로컬)$/);
  if (explanation.source === "rule") await expect(filled.locator(".agent-line")).toContainText("체결되었습니다");
});

// The old "조건 추출" caller (LocalOrder): the source label and the "확인 필요" line are asserted in the
// rendered page. /agent/intent is answered by Playwright route interception, so no model is involved.
async function connectWallet(page, user) {
  // In-memory test signer accepts only sandbox typed data. No transaction RPC.
  await page.exposeFunction("signFixture", async (serialized) => user.signTypedData(JSON.parse(serialized)));
  await page.addInitScript(({ address }) => {
    window.ethereum = {
      on: () => {},
      removeListener: () => {},
      request: async ({ method, params }) => {
        if (method === "eth_accounts" || method === "eth_requestAccounts") return [address];
        if (method === "eth_chainId") return "0x7a69";
        if (method === "eth_signTypedData_v4") return window.signFixture(params[1]);
        throw Error("Unexpected method " + method);
      },
    };
  }, { address: user.address });
}

test("조건 추출 shows where the draft came from and what to check", async ({ page }) => {
  await connectWallet(page, privateKeyToAccount(generatePrivateKey()));
  const base = {
    side: "SELL", whskAmount: "20000", price: "0.08", priceRelation: "이상", hours: null, allowPartial: null,
    requiresConfirmation: true, llmCalls: 1, latencyMs: 5, busy: false, flagged: [], inferred: [], traceId: "0".repeat(32),
  };
  let reply = base;
  await page.route("**/engine/agent/intent", (route) => route.fulfill({ json: reply }));
  await page.goto("/#Demo%20Mode");
  await page.getByRole("button", { name: "지갑 연결" }).click();
  const review = page.locator(".review").filter({ hasText: "LLM 호출" });
  async function extract(answer) {
    reply = { ...base, ...answer };
    await page.getByLabel("자연어 주문 초안").fill("WHSK 2만개 매도, 0.08 USDT 이상");
    await page.getByRole("button", { name: "조건 추출" }).click();
    await expect(review).toBeVisible();
  }

  await extract({ source: "gemini", flagged: ["whskAmount"], inferred: ["side"] });
  await expect(review).toContainText("SELL · 20000 WHSK · 0.08 USDT 이상 · Gemini · LLM 호출 1건");
  await expect(review).not.toContainText("규칙 파서");
  await expect(review.getByText("확인 필요: whskAmount, side", { exact: true })).toBeVisible();

  await extract({ source: "local", flagged: [], inferred: [] });
  await expect(review).toContainText("· 로컬 · LLM 호출 1건");
  await expect(review).not.toContainText("확인 필요");

  await extract({ source: "rule", llmCalls: 0, flagged: ["price"], inferred: [] });
  await expect(review).toContainText("· 규칙 · LLM 호출 0건");
  await expect(review).not.toContainText("규칙 파서");
  await expect(review.getByText("확인 필요: price", { exact: true })).toBeVisible();
});
