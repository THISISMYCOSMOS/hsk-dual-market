// Records, in the institutional trading tab, an institution placing a USD/HKD limit order that matches a
// resting order. The match is written by the app's institutional limit book to institutional_limit_fills.
//
// Starts nothing itself: run the stack first (see the header of docs or the report), then
//   BASE_URL=http://127.0.0.1:5193 node scripts/demo/hackathon-133/capture-institution-book.cjs OUT_DIR
//
// Context A (not recorded): Buy 10,000 USD at 7.80 HKD rests in the book (a counterparty institution).
// Context B (recorded, 1920x1080): Sell 10,000 USD at 7.79 HKD crosses it and fills at the resting price.
// Each browser context is a separate institution: the order key is generated in the page and kept in
// sessionStorage, so the two contexts share nothing except the book.
//
// Env: BASE_URL (required), CHROME_BIN (default Windows Chrome), HEADED=1 to show the window,
//      PACE_MS (default 600, pause between steps), TYPE_MS (default 90, delay per typed character).
// Output in OUT_DIR: institution-book.mp4 (CDP screencast + ffmpeg, as record.cjs), institution-filled.png, institution-timeline.json
const assert = require("node:assert/strict");
const { createRequire } = require("node:module");
const fs = require("node:fs/promises");
const { existsSync } = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "../../..");
const { chromium } = createRequire(path.join(root, "frontend/package.json"))("playwright");
const { recordViewport, installRecordingPointer } = require("./record.cjs");

// record.cjs encodes with the `ffmpeg` on PATH. Add the WinGet shim directory when it is not there.
const winget = path.join(process.env.LOCALAPPDATA || "", "Microsoft", "WinGet", "Links");
if (existsSync(winget)) process.env.PATH = process.env.PATH + path.delimiter + winget;

const baseUrl = process.env.BASE_URL;
if (!baseUrl) throw Error("Set BASE_URL, e.g. http://127.0.0.1:5193");
const out = path.resolve(process.argv[2] || path.join(root, ".runtime/optimarket-133/institution-book"));
const PACE = Number(process.env.PACE_MS || 600);
const TYPE = Number(process.env.TYPE_MS || 90);
const VIEWPORT = { width: 1920, height: 1080 };
const chromeCandidates = [process.env.CHROME_BIN, "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"];
const executablePath = chromeCandidates.find((p) => p && existsSync(p));

const PAIR = "USD / HKD";
const QUANTITY = "10000";
const RESTING = { side: "Buy", price: "7.80" };
const TAKER = { side: "Sell", price: "7.79" };

const pause = (ms = PACE) => new Promise((done) => setTimeout(done, ms));

async function openDesk(page) {
  await page.goto(baseUrl);
  await page.getByRole("button", { name: "Institutional", exact: true }).click();
  await page.getByLabel("Trading pair").selectOption({ label: PAIR });
  await page.getByRole("heading", { name: "USD / HKD" }).waitFor();
}

async function typeInto(locator, text) {
  await locator.click();
  await locator.press("Control+A");
  await locator.press("Backspace");
  await locator.pressSequentially(text, { delay: TYPE });
}

// Fills the Order entry form and submits it. `mark` records a timeline step.
async function placeLimit(page, { side, price }, mark) {
  const entry = page.getByRole("region", { name: "Order entry" });
  await entry.getByRole("group", { name: "Order side" }).getByRole("button", { name: side, exact: true }).click();
  mark(`${side} selected`);
  await pause();
  await typeInto(entry.getByLabel("USD quantity"), QUANTITY);
  mark(`quantity ${QUANTITY} USD typed`);
  await pause();
  await typeInto(entry.getByRole("textbox", { name: /(Maximum purchase|Minimum sale) price/ }), price);
  mark(`limit price ${price} HKD typed`);
  await pause();
  await entry.getByRole("button", { name: "Place order" }).hover();
  await pause();
  await entry.getByRole("button", { name: "Place order" }).click();
  mark("Place order clicked");
}

async function main() {
  await fs.mkdir(out, { recursive: true });
  const launch = { headless: process.env.HEADED !== "1", executablePath, args: ["--force-device-scale-factor=1"] };
  const browser = await chromium.launch(launch);
  const timeline = { baseUrl, pair: PAIR, quantity: QUANTITY, resting: RESTING, taker: TAKER, steps: [] };
  let origin = Date.now();
  const mark = (step, extra = {}) => {
    const now = Date.now();
    timeline.steps.push({ step, at: new Date(now).toISOString(), msSinceRecordingStart: now - origin, ...extra });
    console.log(`[${now - origin} ms] ${step}`);
  };
  try {
    // 1. Resting order from a second institution, not recorded.
    const maker = await browser.newContext({ viewport: VIEWPORT, deviceScaleFactor: 1 });
    const makerPage = await maker.newPage();
    origin = Date.now();
    await openDesk(makerPage);
    await placeLimit(makerPage, RESTING, (s) => mark("resting institution: " + s));
    const makerOrders = makerPage.getByRole("region", { name: "Your orders" });
    await makerOrders.getByText("Buy 10000 USD").waitFor({ timeout: 20000 });
    await makerOrders.getByText("Pending", { exact: true }).waitFor({ timeout: 20000 });
    mark("resting Buy 10000 USD @ 7.80 is OPEN (shown as Pending) in the book");

    // 2. Recorded context: the institution that takes the resting order.
    const taker = await browser.newContext({ viewport: VIEWPORT, deviceScaleFactor: 1 });
    await taker.addInitScript(installRecordingPointer);
    const page = await taker.newPage();
    const video = await recordViewport(page, path.join(out, "institution-book.mp4"));
    origin = Date.now();
    mark("recording started");
    await page.goto(baseUrl);
    await pause(1500);
    mark("home loaded");
    await page.getByRole("button", { name: "Institutional", exact: true }).click();
    mark("Institutional tab opened");
    await pause();
    await page.getByLabel("Trading pair").selectOption({ label: PAIR });
    await page.getByRole("heading", { name: "USD / HKD" }).waitFor();
    mark("USD / HKD pair selected");
    await pause(1000);
    const book = page.locator("details.book-disclosure");
    await book.locator("summary").click();
    await page.locator(".institutional-book-stack").getByText("7.8", { exact: false }).first().waitFor({ timeout: 15000 });
    mark("order book shows the resting bid");
    await pause(2000);
    await book.locator("summary").click();
    await pause();

    await placeLimit(page, TAKER, (s) => mark("taker institution: " + s));
    const orders = page.getByRole("region", { name: "Your orders" });
    await orders.getByText("Matched", { exact: true }).waitFor({ timeout: 30000 });
    mark("UI shows the order Matched (FILLED)");
    await orders.scrollIntoViewIfNeeded();
    const text = (await orders.innerText()).replace(/\s+/g, " ").trim();
    timeline.uiOrdersText = text;
    assert.match(text, /Sell 10000 USD/);
    await pause(2500);
    await page.screenshot({ path: path.join(out, "institution-filled.png"), animations: "disabled", caret: "hide" });
    mark("screenshot institution-filled.png");
    await pause(2500);
    await video.finish();
    await taker.close();
    await maker.close();
    mark("recording finished");
  } finally {
    await browser.close();
    await fs.writeFile(path.join(out, "institution-timeline.json"), JSON.stringify(timeline, null, 2) + "\n");
  }
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
