// Re-records only the explorer scene (v2): ~5 s on Status / Block, then the "Token transfers" tab.
// Read-only: it loads the public testnet explorer page for the demo tx. No wallet, no transaction.
// Usage: CHROME_BIN=... node scripts/demo/hackathon-133/capture-explorer-transfers.cjs OUT_DIR
const assert = require("node:assert/strict");
const { createRequire } = require("node:module");
const fs = require("node:fs/promises");
const path = require("node:path");
const { recordViewport, installRecordingPointer, glider } = require("./record.cjs");

const root = path.resolve(__dirname, "../../..");
const { chromium } = createRequire(path.join(root, "frontend/package.json"))("playwright");
const out = path.resolve(process.argv[2]);
const TX = "0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999";
const SCALE = 1.5;

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN });
  try {
    const context = await browser.newContext({ viewport: { width: 1280, height: 667 }, deviceScaleFactor: SCALE, locale: "en-US", timezoneId: "UTC" });
    await context.addInitScript(installRecordingPointer);
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    await page.goto("https://testnet-explorer.hskchain.net/tx/" + TX, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(6000);
    const success = page.getByText("Success", { exact: true }).first();
    await success.waitFor({ timeout: 60000 });
    const blockLink = page.getByRole("link", { name: "36521165", exact: true }).first();
    await blockLink.waitFor();
    await page.waitForTimeout(800);
    const pointer = glider(page, { x: 900, y: 500 });
    await page.mouse.move(900, 500);
    const rec = await recordViewport(page, path.join(out, "explorer-v2.mp4"), { scale: SCALE });
    const ev = { markers: {} };
    const mark = (n) => { ev.markers[n] = Number(rec.time().toFixed(3)); };
    try {
      mark("loaded");
      await page.waitForTimeout(1400);
      const box = await success.boundingBox();
      await pointer.glideTo(success, { steps: 16, stepDelay: 30, dx: 40 });
      await page.evaluate(({ x, y }) => {
        document.body.style.transformOrigin = `${x}px ${y + window.scrollY}px`;
        document.body.style.transition = "transform 1.2s ease-in-out";
        document.body.style.transform = "scale(1.8)";
      }, { x: box.x - 80, y: box.y + 22 });
      mark("zoomStart");
      await page.waitForTimeout(1400);
      ev.status = await success.innerText();
      ev.block = await blockLink.innerText();
      await page.waitForTimeout(800);
      // Back to normal scale, then open the Token transfers tab.
      await page.evaluate(() => { document.body.style.transform = "none"; });
      await page.waitForTimeout(1300);
      mark("zoomEnd");
      const tab = page.getByRole("tab", { name: "Token transfers" });
      await pointer.glideTo(tab, { steps: 16, stepDelay: 30 });
      await pointer.click();
      mark("tabClick");
      await page.waitForTimeout(2500);
      const body = await page.locator("body").innerText();
      ev.hasWHSK = body.includes("Wrapped HSK");
      ev.hasTUSDT = body.includes("OptiMarket Test USDT");
      ev.addresses = await page.locator('a[href*="/address/"]').evaluateAll((a) => [...new Set(a.map((x) => x.getAttribute("href")))]);
      assert(ev.hasWHSK && ev.hasTUSDT, "Token transfers must list WHSK and tUSDT");
      await page.screenshot({ path: path.join(out, "explorer-v2-transfers.png") });
      await page.waitForTimeout(5500);
      mark("end");
    } finally { await rec.finish(); }
    await fs.writeFile(path.join(out, "explorer-v2-evidence.json"), JSON.stringify(ev, null, 2) + "\n");
    console.log(JSON.stringify(ev));
  } finally { await browser.close(); }
})().catch((e) => { console.error(e.stack || e); process.exit(1); });
