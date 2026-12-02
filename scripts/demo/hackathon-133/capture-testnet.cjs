// Records the testnet-133 scenes (1:02-1:52): the 133 build's Execution History retail receipt card,
// a click on its tx link into the HashKey testnet explorer (zoom on Status and Block), and the
// institutional receipt card. Read-only: it only loads pages; no wallet is connected, no tx is sent.
// Usage: node scripts/demo/hackathon-133/capture-testnet.cjs OUT_DIR   (HSK_133_URL defaults to http://localhost:4318/)
const assert = require("node:assert/strict");
const { createRequire } = require("node:module");
const fs = require("node:fs/promises");
const path = require("node:path");
const { recordViewport, installRecordingPointer, glider } = require("./record.cjs");

const root = path.resolve(__dirname, "../../..");
const { chromium } = createRequire(path.join(root, "frontend/package.json"))("playwright");
const out = path.resolve(process.argv[2] || path.join(root, ".runtime/optimarket-133/testnet"));
const base = new URL(process.env.HSK_133_URL || "http://localhost:4318/");
const VIEWPORT = { width: 1280, height: 667 };
const SCALE = 1.5;
const TX = "0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999";

async function main() {
  assert(["localhost", "127.0.0.1"].includes(base.hostname), "The 133 app must be a local build.");
  await fs.mkdir(out, { recursive: true });
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN });
  const evidence = { url: base.href + "#Execution%20History", markers: {}, stills: {} };
  try {
    const context = await browser.newContext({ viewport: VIEWPORT, deviceScaleFactor: SCALE, locale: "en-US", timezoneId: "UTC" });
    await context.addInitScript(installRecordingPointer);
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    await page.goto(base.href + "#Execution%20History", { waitUntil: "networkidle" });
    evidence.header = (await page.getByTestId("settlement-chain").innerText()).trim();
    assert.match(evidence.header, /HashKey Testnet 133/);
    const card = page.getByRole("region", { name: "Retail testnet settlement receipt" });
    await card.waitFor();
    const text = await card.innerText();
    assert(text.includes(TX), "The card must show the demo tx");
    const cell = (row, column) => card.locator("tbody tr").nth(row).locator("td").nth(column).innerText();
    evidence.card = {
      chainId: await card.locator("dd").nth(0).innerText(),
      settlementTx: (await card.locator("dd").nth(1).innerText()).replace(/\s*↗$/, ""),
      blockStatusRoute: await card.locator("dd").nth(2).innerText(),
      seller: { gave: await cell(0, 1), got: await cell(0, 2), dexBenchmark: await cell(0, 3), fee: await cell(0, 4) },
      buyer: { gave: await cell(1, 1), got: await cell(1, 2), dexBenchmark: await cell(1, 3), fee: await cell(1, 4) },
      note: (await card.locator("p").last().innerText()).trim(),
    };
    const institution = page.locator("section.panel", { has: page.getByRole("heading", { name: "Testnet settlement receipt", exact: true }) });
    evidence.institution = {
      settlementTx: (await institution.locator("dd").nth(1).innerText()).replace(/\s*↗$/, ""),
      blockStatus: await institution.locator("dd").nth(2).innerText(),
    };
    // Start on the retail card (the page's top card shows the 133 build's unrelated execution-API state).
    await card.evaluate((node) => window.scrollTo(0, node.getBoundingClientRect().top + window.scrollY - 14));
    await page.waitForTimeout(500);
    const pointer = glider(page, { x: 900, y: 600 });
    await page.mouse.move(900, 600);

    const recorder = await recordViewport(page, path.join(out, "card.mp4"), { scale: SCALE });
    const mark = (name) => { evidence.markers[name] = Number(recorder.time().toFixed(3)); };
    const still = async (p, name) => { await p.screenshot({ path: path.join(out, name + ".png") }); evidence.stills[name] = name + ".png"; };
    const link = card.getByRole("link", { name: new RegExp(TX) });
    let popup;
    try {
      mark("card");
      await page.waitForTimeout(600);
      await pointer.glideTo(link, { steps: 16, stepDelay: 30 });
      mark("txHover");
      await still(page, "card");
      await page.waitForTimeout(4700);
      await pointer.glideTo(card.locator("tbody tr").nth(0).locator("td").nth(2), { steps: 16, stepDelay: 30 });
      mark("seller");
      await page.waitForTimeout(6300);
      await pointer.glideTo(card.locator("tbody tr").nth(1).locator("td").nth(1), { steps: 14, stepDelay: 30 });
      mark("buyer");
      await page.waitForTimeout(6300);
      await pointer.glideTo(card.locator("p").last(), { steps: 16, stepDelay: 30, dx: -200 });
      mark("note");
      await still(page, "card-note");
      await page.waitForTimeout(8000);
      mark("linkGlide");
      await pointer.glideTo(link, { steps: 16, stepDelay: 30 });
      await page.waitForTimeout(300);
      mark("linkClick");
      [popup] = await Promise.all([context.waitForEvent("page"), pointer.click()]);
      await page.waitForTimeout(300);
      mark("cardEnd");
    } finally {
      await recorder.finish();
    }

    // Explorer tab opened by the card link.
    evidence.explorerUrl = popup.url();
    await popup.waitForLoadState("domcontentloaded");
    assert.equal(new URL(popup.url()).hostname, "testnet-explorer.hskchain.net");
    const success = popup.getByText("Success", { exact: true }).first();
    await success.waitFor({ timeout: 60000 });
    const blockLink = popup.getByRole("link", { name: "36521165", exact: true }).first();
    await blockLink.waitFor();
    await popup.waitForTimeout(800);
    const explorer = glider(popup, { x: 900, y: 500 });
    await popup.mouse.move(900, 500);
    const rec2 = await recordViewport(popup, path.join(out, "explorer.mp4"), { scale: SCALE });
    const mark2 = (name) => { evidence.markers["explorer_" + name] = Number(rec2.time().toFixed(3)); };
    try {
      mark2("loaded");
      await still(popup, "explorer");
      await popup.waitForTimeout(1800);
      const box = await success.boundingBox();
      await explorer.glideTo(success, { steps: 16, stepDelay: 30, dx: 40 });
      // Visual zoom only: scale the rendered page around the Status / Block rows.
      await popup.evaluate(({ x, y }) => {
        document.body.style.transformOrigin = `${x}px ${y + window.scrollY}px`;
        document.body.style.transition = "transform 1.2s ease-in-out";
        document.body.style.transform = "scale(1.8)";
      }, { x: box.x + 0 - 80, y: box.y + 22 });
      mark2("zoomStart");
      await popup.waitForTimeout(1400);
      mark2("zoomed");
      await still(popup, "explorer-zoom");
      evidence.explorer = {
        statusText: await success.innerText(),
        blockText: await blockLink.innerText(),
        hashShown: (await popup.locator("body").innerText()).includes(TX),
      };
      await popup.waitForTimeout(8500);
      mark2("end");
    } finally {
      await rec2.finish();
    }
    await popup.close();

    // Institutional receipt card on the same 133 app.
    await page.bringToFront();
    const rec3 = await recordViewport(page, path.join(out, "institution.mp4"), { scale: SCALE });
    const mark3 = (name) => { evidence.markers["institution_" + name] = Number(rec3.time().toFixed(3)); };
    try {
      mark3("start");
      await page.waitForTimeout(300);
      await institution.evaluate((node) => window.scrollTo({ top: node.getBoundingClientRect().top + window.scrollY - 14, behavior: "smooth" }));
      await page.waitForTimeout(1300);
      mark3("card");
      await pointer.glideTo(institution.locator("dd").nth(2), { steps: 16, stepDelay: 30 });
      await still(page, "institution");
      await page.waitForTimeout(6500);
      mark3("end");
    } finally {
      await rec3.finish();
    }
  } finally {
    await browser.close();
  }
  await fs.writeFile(path.join(out, "testnet-evidence.json"), JSON.stringify(evidence, null, 2) + "\n");
  console.log(JSON.stringify(evidence, null, 1));
}

main().catch((error) => { console.error(error.stack || error); process.exitCode = 1; });
