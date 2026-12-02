// Exercise institutional buy and sell settlement through the shared workspace.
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
  let code;
  try {
    return await Promise.race([
      new Promise((resolve, reject) => {
        timer = setTimeout(() => reject(Error("Workspace startup timed out")), 150000);
        lines.on("line", (line) => {
          const authorization = line.match(/Execution authorization: ([\w-]+)/);
          if (authorization) code = authorization[1];
          if (line.includes("Retail and Institutional ready")) {
            if (code) resolve(code);
            else reject(Error("Institutional execution authorization missing"));
          }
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
    { cwd: root, env: { ...process.env, ...ports }, stdio: ["ignore", "pipe", "inherit"] },
  );
  const stopped = new Promise((resolve) => {
    server.once("exit", (code, signal) => resolve(code ?? signal));
    server.once("error", (error) => resolve(error.message));
  });
  let browser;
  try {
    const code = await waitForWorkspace(server, stopped);
    const chrome =
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
    browser = await chromium.launch({
      executablePath:
        process.env.CHROME_BIN || (existsSync(chrome) ? chrome : undefined),
    });
    const page = await browser.newPage({
      baseURL: "http://127.0.0.1:" + ports.HSK_FORK_UI_PORT,
      viewport: { width: 1440, height: 810 },
    });
    await page.goto("/");
    const activity = await page.request.get("/engine/agent/activity");
    expect(activity.ok()).toBeTruthy();
    expect((await activity.json()).network).toBe("MAINNET_FORK");
    const privateApi = await page.request.get("/institution-api/health");
    expect(privateApi.ok()).toBeTruthy();
    await page
      .getByRole("button", { name: "Institutional", exact: true })
      .click();
    await page.getByRole("button", { name: "Venue execution", exact: true }).click();
    await page.getByRole("button", { name: "Quote / settlement" }).click();
    await page.getByLabel("Final settlement").selectOption("Local EVM");
    await page.getByLabel("Execution authorization").fill(code);
    const tokens = process.argv.includes("--tokens");
    for (const side of ["Sell", "Buy"]) {
      const asset = tokens ? (side === "Sell" ? "WETH" : "WBTC") : "USD";
      const currency = tokens && side === "Sell" ? "USD" : "HKD";
      await page.getByLabel("Trading asset").selectOption(asset);
      await page.getByLabel("Settlement currency").selectOption(currency);
      await page
        .getByRole("group", { name: "Order side" })
        .getByRole("button", { name: side, exact: true })
        .click();
      const receipt = page.waitForResponse(
        async (r) =>
          r.url().endsWith("/institutional/settlement") &&
          r.ok() &&
          (await r.json()).status === "Confirmed",
        { timeout: 45000 },
      );
      await page.getByRole("button", { name: "Auto Trade" }).click();
      const result = await (await receipt).json();
      await expect(page.getByRole("status", { name: "Execution status" })).toContainText("Confirmed");
      await expect(
        page.getByRole("group", { name: "Route costs" }),
      ).toContainText("Receipt L2 gas");
      if (
        result.details.chainId !== 31337 ||
        result.details.balancesReconciled !== true ||
        result.asset !== asset ||
        result.details.asset !== asset ||
        result.amount !==
          (asset === "WETH" ? 1 : asset === "WBTC" ? 0.1 : 10000) ||
        result.unit !== currency ||
        result.details.quoteCurrency !== currency ||
        result.side !== side ||
        (!tokens &&
          (side === "Sell" ? result.seller !== 25.8 : result.buyer !== 34)) ||
        result.details.settlementInstrument !== "Test tokens only"
      )
        throw Error("Invalid local settlement");
      const flows = Object.values(result.details.walletDeltas);
      const delta = side === "Sell" ? -10000 : 10000;
      if (
        !flows.some(
          ([usd, hkd]) => usd === delta && Math.sign(hkd) === -Math.sign(usd),
        ) ||
        flows.reduce((sum, v) => sum + v[0], 0) !== 0 ||
        flows.reduce((sum, v) => sum + v[1], 0) !== 0
      )
        throw Error("Unbalanced FX settlement");
    }
    console.log(
      "Shared workspace, execution activity, private API and local EVM buy/sell receipts verified",
    );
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
