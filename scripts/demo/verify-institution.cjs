// Exercise the encrypted browser order through the opt-in, isolated EVM relay.
const { createRequire } = require("node:module");
const { resolve } = require("node:path");
const { existsSync, writeFileSync } = require("node:fs");
const { spawn } = require("node:child_process");
const root = resolve(__dirname, "../.."),
  local = createRequire(resolve(root, "frontend/package.json"));
const { chromium, expect } = local("@playwright/test");

async function verify() {
  const server = spawn(
    resolve(root, ".runtime/venv/bin/python"),
    ["scripts/demo/institution.py", "--serve", "--local", "--port", "5194"],
    { cwd: root, stdio: ["ignore", "pipe", "pipe"] },
  );
  let browser;
  try {
    const code = await new Promise((ok, fail) => {
      const timeout = setTimeout(
        () => fail(Error("Relay startup timed out")),
        45000,
      );
      server.once("exit", () => {
        clearTimeout(timeout);
        fail(Error("Relay exited"));
      });
      server.stdout.on("data", (chunk) => {
        const match = chunk
          .toString()
          .match(/one-shot execution code ([\w-]+)/);
        if (match) {
          clearTimeout(timeout);
          ok(match[1]);
        }
      });
    });
    const chrome =
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
    browser = await chromium.launch({
      executablePath:
        process.env.CHROME_BIN || (existsSync(chrome) ? chrome : undefined),
    });
    const page = await browser.newPage({
      viewport: { width: 1440, height: 810 },
    });
    await page.goto("http://127.0.0.1:5194");
    await page
      .getByRole("button", { name: "Institutional", exact: true })
      .click();
    await page.getByRole("button", { name: "Venue execution", exact: true }).click();
    await page.getByRole("button", { name: "Quote / settlement" }).click();
    await page.getByRole("button", { name: "Details" }).click();
    await page.getByLabel("Final settlement").selectOption("Local EVM");
    await page.getByLabel("One-shot execution code").fill(code);
    await page.getByLabel("Close details").click();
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
      await expect(page.getByRole("status")).toHaveText("✓ Confirmed");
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
      if (tokens) continue;
      const suffix = side === "Buy" ? "-buy" : "";
      await page.screenshot({
        path: resolve(
          root,
          ".runtime/reports/institution-confirmed" + suffix + ".png",
        ),
        animations: "disabled",
      });
      writeFileSync(
        resolve(
          root,
          ".runtime/reports/institution-local" + suffix + ".json",
        ),
        JSON.stringify(result.details, null, 2) + "\n",
      );
    }
    console.log(
      "Sell and Buy confirmed on local EVM with signed direction and balanced wallet deltas",
    );
  } finally {
    if (browser) await browser.close();
    server.kill("SIGINT");
  }
}
verify().catch((e) => {
  console.error(e.message);
  process.exitCode = 1;
});
