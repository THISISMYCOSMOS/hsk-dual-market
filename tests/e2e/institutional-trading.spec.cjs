const { createRequire } = require("node:module");
const path = require("node:path");
const fs = require("node:fs/promises");
const os = require("node:os");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { randomBytes, createHash } = require("node:crypto");

const root = path.resolve(__dirname, "../..");
const local = createRequire(path.join(root, "frontend/package.json"));
const { test, expect } = local("@playwright/test");
const { generatePrivateKey, privateKeyToAccount } = local("viem/accounts");
const scope = "private-browser";

async function registerFixture(request, owner, peer, token, side) {
  const headers = { Authorization: "Bearer " + token };
  const order = {
    scope,
    owner: owner.address,
    account: owner.address,
    asset: "WHSK",
    side,
    lots: 100,
    limitMicroUSDTPerLot: side === "BUY" ? 120 : 100,
    maxCost: 10,
    maxFee: 5,
    minimumImprovement: 1,
    minimumRemainingLots: 0,
    approvedPeers: [peer.address],
    partial: false,
    expiry: Math.floor(Date.now() / 1000) + 300,
    nonce: "0x" + randomBytes(32).toString("hex"),
    salt: "0x" + randomBytes(32).toString("hex"),
    settlement: "MOCK",
    benchmark: "SIGNED_LIMIT",
  };
  const commitment = await request.post("/institution-api/commitment", {
    headers,
    data: order,
  });
  await expect(commitment).toBeOK();
  const { digest } = await commitment.json();
  const signature = await owner.signMessage({ message: { raw: digest } });
  const registered = await request.post("/institution-api/orders", {
    headers,
    data: { order, signature },
  });
  await expect(registered).toBeOK();
  return (await registered.json()).orderId;
}

test("unified institutional limit desk reviews and settles existing account orders", async ({
  browser,
  request,
}) => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "hsk-private-ui-"));
  const owners = [
    privateKeyToAccount(generatePrivateKey()),
    privateKeyToAccount(generatePrivateKey()),
  ];
  const tokens = owners.map(() => randomBytes(32).toString("hex"));
  const principals = Object.fromEntries(
    owners.map((owner, i) => [
      createHash("sha256").update(tokens[i]).digest("hex"),
      { owner: owner.address, role: "trader" },
    ]),
  );
  const key = path.join(dir, "key");
  const config = path.join(dir, "config");
  await fs.writeFile(key, randomBytes(32).toString("hex"), { mode: 0o600 });
  await fs.writeFile(
    config,
    JSON.stringify({
      scope,
      principals,
      legCost: 1,
      operatorCost: 2,
      minimumProfit: 0,
      balances: {
        [owners[0].address]: { WHSK: 100 },
        [owners[1].address]: { USDT: 20000 },
      },
    }),
    { mode: 0o600 },
  );
  const server = spawn(
    path.join(root, ".runtime/venv/bin/uvicorn"),
    [
      "backend.app.institutional.service:create_app",
      "--factory",
      "--host",
      "127.0.0.1",
      "--port",
      "18770",
      "--no-access-log",
    ],
    {
      cwd: root,
      env: {
        ...process.env,
        HSK_INSTITUTION_CONFIG: config,
        HSK_INSTITUTION_KEY_FILE: key,
        HSK_INSTITUTION_DB: path.join(dir, "book.db"),
      },
    },
  );
  const stopped = once(server, "exit");
  const pages = [];
  try {
    await new Promise((resolve, reject) => {
      server.stderr.on("data", (chunk) => {
        if (String(chunk).includes("Uvicorn running on")) resolve();
      });
      server.once("exit", () => reject(Error("Institution server exited")));
    });
    for (const [i, owner] of owners.entries()) {
      const orderId = await registerFixture(
        request,
        owner,
        owners[1 - i],
        tokens[i],
        i ? "BUY" : "SELL",
      );
      const page = await browser.newPage({ baseURL: "http://127.0.0.1:5188" });
      pages.push(page);
      await page.goto("/");
      await page
        .getByRole("button", { name: "Institutional", exact: true })
        .click();
      await page.getByLabel("Trading pair", { exact: true }).selectOption("WETH/USD");
      await expect(
        page.getByRole("button", { name: "Place order", exact: true }),
      ).toBeVisible();
      await expect(
        page.getByRole("region", { name: "Your orders", exact: true }),
      ).toBeVisible();
      await expect(
        page.getByRole("heading", { name: "Signed limit", exact: true }),
      ).toHaveCount(0);
      await expect(
        page.getByRole("button", { name: "Sign and register order" }),
      ).toHaveCount(0);
      await expect(page.getByRole("button", { name: "Connect account", exact: true })).toBeHidden();
      await page.getByRole("button", { name: "Account", exact: true }).click();
      await page
        .getByRole("button", { name: "Connect account", exact: true })
        .click();
      const tokenField = page.getByLabel("Access token");
      await tokenField.fill(tokens[i]);
      await page
        .getByRole("button", { name: "Show token", exact: true })
        .click();
      await expect(tokenField).toHaveAttribute("type", "text");
      await page
        .getByRole("button", { name: "Hide token", exact: true })
        .click();
      await page.getByRole("button", { name: "Connect session" }).click();
      await page.getByLabel("Recent orders").selectOption(orderId);
      await expect(page.getByLabel("Order ID", { exact: true })).toHaveValue(
        orderId,
      );
      await expect(
        page.getByRole("button", { name: "Preview settlement" }),
      ).toBeVisible();
    }
    const [seller, buyer] = pages;
    await seller.getByRole("button", { name: "Retail", exact: true }).click();
    await seller
      .getByRole("button", { name: "Institutional", exact: true })
      .click();
    const account = seller.getByRole("button", { name: "Account", exact: true });
    if (await account.getAttribute("aria-expanded") === "false") await account.click();
    await expect(seller.getByLabel("Order ID", { exact: true })).toHaveValue(
      /^0x[0-9a-f]{64}$/,
    );
    await seller.getByRole("button", { name: "Funding", exact: true }).click();
    await seller.getByLabel("Target cash balance").fill("0.01");
    await seller.getByLabel("Deadline").fill("2099-01-01T12:00");
    await seller
      .getByRole("button", { name: "Calculate funding plan" })
      .click();
    await expect(seller.getByText("Target achievable")).toBeVisible();
    await seller.getByRole("button", { name: "Review goal with AI" }).click();
    await expect(
      seller.getByText("Model unavailable", { exact: false }),
    ).toBeVisible();
    await seller.getByRole("button", { name: "Orders", exact: true }).click();
    const privateAssistant = seller.getByRole("complementary", { name: "Private order assistant" });
    const privateStream = seller.waitForResponse("**/institution-api/agent/chat/stream");
    await privateAssistant.getByRole("textbox").fill("Why is my order waiting?");
    await privateAssistant.getByRole("button", { name: "Send", exact: true }).click();
    const privateReply = await privateStream;
    expect(privateReply.ok()).toBe(true);
    expect(privateReply.headers()["content-type"]).toContain("application/x-ndjson");
    await expect(privateAssistant.locator(".assistant-thread").getByText("Filled quantity", { exact: true })).toBeVisible();
    await privateAssistant.getByText("Sources", { exact: true }).click();
    await expect(privateAssistant.getByText("Private institutional ledger", { exact: true })).toBeVisible();
    await seller.getByRole("button", { name: "Preview settlement" }).click();
    await seller.getByRole("button", { name: "Confirm settlement" }).click();
    await expect(
      seller.getByText("Mock-ledger settlement recorded locally", { exact: false }),
    ).toBeVisible();
    await expect(seller.getByText("Settlement confirmed")).toHaveCount(0);
    await buyer.getByRole("button", { name: "Load order" }).click();
    await expect(
      buyer.getByRole("heading", { name: "Fill receipt" }),
    ).toBeVisible();
    await expect(buyer.getByText("not an on-chain record")).toBeVisible();
    const controls = await seller.locator("main button, main label, main h1, main h2").allTextContents();
    expect(controls.join(" ")).not.toMatch(/[가-힣]/);
  } finally {
    await Promise.all(pages.map((page) => page.close()));
    server.kill("SIGTERM");
    await stopped;
    await fs.rm(dir, { recursive: true, force: true });
  }
});
