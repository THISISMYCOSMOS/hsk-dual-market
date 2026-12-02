// Records the receiving side of the institutional settlement: the institution wallet's page on the
// HashKey testnet explorer, Token transfers tab, with the settlement's incoming test cash token.
// Read-only: public explorer pages only. No wallet, no transaction.
// Usage: CHROME_BIN=... WALLET=0x... TX=0x... node scripts/demo/hackathon-133/capture-institution-receive.cjs OUT_DIR
const assert = require("node:assert/strict");
const { createRequire } = require("node:module");
const fs = require("node:fs/promises");
const path = require("node:path");
const { recordViewport, installRecordingPointer, glider } = require("./record.cjs");

const root = path.resolve(__dirname, "../../..");
const { chromium } = createRequire(path.join(root, "frontend/package.json"))("playwright");
const out = path.resolve(process.argv[2]);
const WALLET = process.env.WALLET, TX = process.env.TX;
assert(/^0x[0-9a-fA-F]{40}$/.test(WALLET || "") && /^0x[0-9a-fA-F]{64}$/.test(TX || ""), "WALLET and TX required");
// Half of the 1920-wide frame: the video places this next to the app.
const VIEW = { width: 640, height: 667 }, SCALE = 1.5;

(async () => {
  await fs.mkdir(out, { recursive: true });
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN });
  try {
    const context = await browser.newContext({ viewport: VIEW, deviceScaleFactor: SCALE, locale: "en-US", timezoneId: "UTC" });
    await context.addInitScript(installRecordingPointer);
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    await page.goto(`https://testnet-explorer.hskchain.net/address/${WALLET}?tab=token_transfers`, { waitUntil: "domcontentloaded" });
    const link = page.locator(`a[href*="/tx/${TX}"]`).first();
    await link.waitFor({ timeout: 90000 });
    await page.waitForTimeout(1500);
    const pointer = glider(page, { x: 320, y: 120 });
    await page.mouse.move(320, 120);
    const rec = await recordViewport(page, path.join(out, "receive.mp4"), { scale: SCALE });
    const ev = { wallet: WALLET, tx: TX, markers: {} };
    const mark = (n) => { ev.markers[n] = Number(rec.time().toFixed(3)); };
    try {
      mark("loaded");
      await page.waitForTimeout(1800);
      await link.scrollIntoViewIfNeeded();
      // Point at the amount, not the hash link, so the hash tooltip does not cover from -> to.
      await pointer.glideTo(page.getByText("Value", { exact: true }).first(), { steps: 18, stepDelay: 30, dx: 90 });
      mark("onTransfer");
      const row = page.locator("tr, [data-testid*=row], div").filter({ has: link }).last();
      ev.rowText = (await row.innerText()).replace(/\s+/g, " ").slice(0, 400);
      await page.screenshot({ path: path.join(out, "receive.png") });
      await page.waitForTimeout(6000);
      mark("end");
    } finally { await rec.finish(); }
    ev.bodyHasTx = (await page.locator("body").innerText()).includes(TX.slice(0, 10));
    await fs.writeFile(path.join(out, "receive-evidence.json"), JSON.stringify(ev, null, 2) + "\n");
    console.log(JSON.stringify(ev));
  } finally { await browser.close(); }
})().catch((e) => { console.error(e.stack || e); process.exit(1); });
