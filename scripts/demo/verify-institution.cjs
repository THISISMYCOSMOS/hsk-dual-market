// Cross institutional orders through the shared workspace using an isolated book.
const { createRequire } = require("node:module");
const { resolve } = require("node:path");
const { existsSync } = require("node:fs");
const { spawn } = require("node:child_process");
const { createServer } = require("node:net");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const root = resolve(__dirname, "../.."),
  local = createRequire(resolve(root, "frontend/package.json"));
const { chromium, expect } = local("@playwright/test");

async function reservePorts(names) {
  const sockets = [];
  const env = {};
  try {
    for (const name of names) {
      const socket = createServer();
      sockets.push(socket);
      socket.listen(0, "127.0.0.1");
      await once(socket, "listening");
      env[name] = String(socket.address().port);
    }
    return env;
  } finally {
    await Promise.all(
      sockets.map((socket) => new Promise((done) => socket.close(done))),
    );
  }
}

async function waitForWorkspace(server, stopped) {
  const lines = createInterface({ input: server.stdout });
  let timer;
  try {
    return await Promise.race([
      new Promise((resolve, reject) => {
        timer = setTimeout(() => reject(Error("Workspace startup timed out")), 150000);
        lines.on("line", (line) => {
          if (line.includes("Retail and Institutional ready")) resolve();
        });
      }),
      stopped.then((status) => {
        throw Error("Workspace exited before it was ready" + (status ? " · " + status : ""));
      }),
    ]);
  } finally {
    clearTimeout(timer);
    lines.close();
    server.stdout.resume();
  }
}

async function verify() {
  const ports = await reservePorts([
    "HSK_FORK_UI_PORT",
    "HSK_FORK_API_PORT",
    "HSK_FORK_RPC_PORT",
    "HSK_PRIVATE_PORT",
  ]);
  const server = spawn(
    resolve(root, ".runtime/venv/bin/python"),
    ["-m", "scripts.demo.full_stack"],
    { cwd: root, env: { ...process.env, ...ports, HSK_FORK_INSTITUTIONAL_DB: "" }, stdio: ["ignore", "pipe", "inherit"] },
  );
  const stopped = new Promise((resolve) => {
    server.once("exit", (code, signal) => resolve(code ?? signal));
    server.once("error", (error) => resolve(error.message));
  });
  let browser;
  try {
    await waitForWorkspace(server, stopped);
    const chrome =
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
    browser = await chromium.launch({
      executablePath:
        process.env.CHROME_BIN || (existsSync(chrome) ? chrome : undefined),
    });
    const options = {
      baseURL: "http://127.0.0.1:" + ports.HSK_FORK_UI_PORT,
      viewport: { width: 1440, height: 810 },
    };
    const seller = await browser.newPage(options);
    const buyer = await browser.newPage(options);
    const retail = await seller.request.get("/engine/health");
    expect(retail.ok()).toBeTruthy();
    expect((await retail.json()).network).toBe("MAINNET_FORK");
    const privateApi = await seller.request.get("/institution-api/health");
    expect(privateApi.ok()).toBeTruthy();
    for (const page of [seller, buyer]) {
      await page.goto("/");
      await page.getByRole("button", { name: "Institutional", exact: true }).click();
      await expect(page.getByRole("heading", { name: "HSK / USD", exact: true })).toBeVisible();
      await expect(page.getByRole("group", { name: "Order type", exact: true })).toHaveCount(0);
    }
    async function place(page, side, quantity) {
      await page.getByRole("group", { name: "Order side" }).getByRole("button", { name: side }).click();
      await page.getByLabel("HSK quantity", { exact: true }).fill(quantity);
      await page.getByLabel(side === "Sell" ? /Minimum sale price/ : /Maximum purchase price/).fill("0.20");
      const [response] = await Promise.all([
        page.waitForResponse(r => r.url().endsWith("/institutional/preorders") && r.request().method() === "POST"),
        page.getByRole("button", { name: "Place order", exact: true }).click(),
      ]);
      expect(response.ok()).toBeTruthy();
      return response.json();
    }
    expect((await place(seller, "Sell", "100")).status).toBe("OPEN");
    const sellReceipt = seller.getByRole("region", { name: "Your orders" });
    await expect(sellReceipt.getByText("Pending", { exact: true })).toBeVisible();
    const fill = await place(buyer, "Buy", "50");
    expect(fill).toMatchObject({ status: "FILLED", filledQuantity: "50", remainingQuantity: "0" });
    await expect(sellReceipt.getByText("Partially matched", { exact: true })).toBeVisible();
    await expect(sellReceipt).toContainText("50 HSK remaining");
    await sellReceipt.getByRole("button", { name: "Cancel order" }).click();
    await expect(sellReceipt.getByText("Cancelled", { exact: true })).toBeVisible();
    console.log("Unified institutional HSK/USD pending, fill, remainder and cancellation verified");
  } finally {
    try {
      if (browser) await browser.close();
    } finally {
      server.kill("SIGINT");
      await stopped;
    }
  }
}
verify().catch((e) => {
  console.error(e.message);
  process.exitCode = 1;
});
