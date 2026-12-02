// Records the receiving side of the institutional book fill settled on chain 133 (v3, scene "Settled on 133").
// Read-only: it loads the public explorer tx page and makes eth_call / eth_getTransactionReceipt requests to the
// public testnet RPC. No wallet, no key, no transaction.
//   right 1: explorer tx page (Success + block), 640x643 viewport at scale 1.5 = 960x964
//   right 2: a panel with the real balanceOf results at block-1 and block (asserted against
//            reports/dual-market/institution-book-133.json at capture time)
//   left   : the app at Matched / FILLED (still from the app recording): Your orders card + order assistant card
// The three parts are composed with ffmpeg into OUT_DIR/institution-chain.mp4 (1920x1000, 12 s).
// Usage: CHROME_BIN=... APP_PNG=institution-filled.png node scripts/demo/hackathon-133/capture-institution-chain.cjs OUT_DIR
const assert = require("node:assert/strict");
const { createRequire } = require("node:module");
const { execFile: execute } = require("node:child_process");
const { promisify } = require("node:util");
const fs = require("node:fs/promises");
const path = require("node:path");
const { recordViewport, installRecordingPointer, glider } = require("./record.cjs");

const execFile = promisify(execute);
const root = path.resolve(__dirname, "../../..");
const { chromium } = createRequire(path.join(root, "frontend/package.json"))("playwright");
const out = path.resolve(process.argv[2] || "institution");
const APP_PNG = path.resolve(process.env.APP_PNG || "");
const RPC = process.env.RPC_URL || "https://testnet.hsk.xyz";
const VIEW = { width: 640, height: 643 }, SCALE = 1.5;
const EXPLORER_SECONDS = 8, PANEL_SECONDS = 7;
// v3.1: the explorer half is a still cut from explorer.mp4 before the pointer glide (pointer sits below the
// crop there), so no synthetic pointer is parked on Success. COMPOSE_ONLY=1 rebuilds institution-chain.mp4 from
// the existing explorer.mp4 / panel.mp4 / evidence without any network call or new recording.
const STILL_AT = 0.5, EXPLORER_CROP = { w: 960, h: 770, x: 0, y: 0 }, BG = "#16191c";

const evidence = JSON.parse(require("node:fs").readFileSync(path.join(root, "reports/dual-market/institution-book-133.json"), "utf8"));
const S = evidence.settlement, D = evidence.deployment;
const WALLET = S.institution, TX = S.txHash, BLOCK = S.block;
const TOKENS = [{ name: "test USD", addr: D.assetToken, decimals: 0, sign: S.walletDeltas[WALLET][0] },
  { name: "test HKD", addr: D.cashToken, decimals: 6, sign: S.walletDeltas[WALLET][1] }];
const EXPECT = { "test USD": -10000, "test HKD": 78000 };

async function rpc(method, params) {
  const res = await fetch(RPC, { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) });
  const body = await res.json();
  assert(!body.error, `${method}: ${JSON.stringify(body.error)}`);
  return body.result;
}
const hex = (n) => "0x" + n.toString(16);
const balanceOf = async (token, wallet, block) => BigInt(await rpc("eth_call", [{ to: token,
  data: "0x70a08231" + wallet.slice(2).toLowerCase().padStart(64, "0") }, hex(block)]));
const grp = (n) => n.toLocaleString("en-US", { maximumFractionDigits: 6 });
const signed = (n) => (n > 0 ? "+" : n < 0 ? "-" : "") + grp(Math.abs(n));
const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);

async function readChain() {
  assert.equal(Number(BigInt(await rpc("eth_chainId", []))), 133);
  const receipt = await rpc("eth_getTransactionReceipt", [TX]);
  assert.equal(Number(BigInt(receipt.status)), 1, "tx status");
  assert.equal(Number(BigInt(receipt.blockNumber)), BLOCK, "tx block");
  const rows = [];
  for (const t of TOKENS) {
    const before = await balanceOf(t.addr, WALLET, BLOCK - 1), after = await balanceOf(t.addr, WALLET, BLOCK);
    const unit = 10 ** t.decimals;
    const b = Number(before) / unit, a = Number(after) / unit, delta = Number(after - before) / unit;
    assert.equal(delta, EXPECT[t.name], `${t.name} change`);
    assert.equal(Number(after - before), t.sign, `${t.name} equals the evidence file`);
    rows.push({ name: t.name, addr: t.addr, before: b, after: a, delta });
  }
  return { rows, status: Number(BigInt(receipt.status)), block: Number(BigInt(receipt.blockNumber)) };
}

function panelPage(chain) {
  const short = (a) => a.slice(0, 8) + "…" + a.slice(-6);
  const line = (r) => `<tr><td>${r.name}</td><td>${grp(r.before)}</td><td>${grp(r.after)}</td><td class="d ${r.delta < 0 ? "neg" : "pos"}">${signed(r.delta)}</td></tr>`;
  return `<!doctype html><html lang="en"><meta charset="utf-8"><style>
  html,body{margin:0;height:100%;background:#0b0f14}
  .win{position:absolute;inset:10px;border:1px solid #2a3440;border-radius:10px;background:#0d1117;overflow:hidden;
       font:17px/1.6 "Cascadia Mono",Consolas,"Courier New",monospace;color:#d6dde6;display:flex;flex-direction:column}
  .bar{height:32px;flex:none;display:flex;align-items:center;padding:0 14px;background:#161b22;border-bottom:1px solid #2a3440;font:14px system-ui,sans-serif;color:#9edbce;font-weight:650}
  .body{flex:1;display:flex;flex-direction:column;justify-content:center;padding:0 24px 12px}
  .dim{color:#7d8996}.p{color:#7ee0c3}
  table{border-collapse:collapse;width:100%;margin:22px 0}
  th{text-align:right;color:#8a97a5;font-weight:500;padding:6px 6px;border-bottom:1px solid #2a3440;font-size:15px}
  th:first-child,td:first-child{text-align:left}
  td{padding:12px 6px;text-align:right;border-bottom:1px solid #1d2630;font-size:19px}
  td.d{font-weight:700;font-size:28px}.neg{color:#ff9a8a}.pos{color:#6be4a0}
  .ok{color:#6be4a0}
</style><body><div class="win"><div class="bar">Read-only balance check · chain 133</div><div class="body">
<div class="dim">balanceOf(institution wallet), eth_call at two blocks</div>
<div>wallet <span class="p">${esc(WALLET)}</span></div>
<table><tr><th></th><th>block ${chain.block - 1}</th><th>block ${chain.block}</th><th>change</th></tr>${chain.rows.map(line).join("")}</table>
<div class="dim">tx ${short(TX)} · status <span class="ok">${chain.status}</span> · block ${chain.block}</div>
</div></div></body></html>`;
}

function framePage(appPng) {
  const url = "data:image/png;base64," + require("node:fs").readFileSync(appPng).toString("base64");
  // Left half (960x964 under a 36 px label strip): the app's "Your orders" card (Matched) and the order
  // assistant's FILLED card, cropped from the 1920x1080 still and stacked, centred in the half.
  const crop = (id, x, y, w, h, s, left, top) => `#${id}{left:${left}px;top:${top}px;width:${Math.round(w * s)}px;height:${Math.round(h * s)}px;` +
    `background-size:${1920 * s}px ${1080 * s}px;background-position:-${x * s}px -${y * s}px}`;
  const orders = { x: 800, y: 240, w: 502, h: 190, s: 1.75 }, filled = { x: 1320, y: 226, w: 320, h: 222, s: 1.9 };
  const gap = 34, total = orders.h * orders.s + gap + filled.h * filled.s, top = 36 + Math.round((964 - total) / 2);
  return `<!doctype html><html><meta charset="utf-8"><style>
  html,body{margin:0;width:1920px;height:1000px;background:${BG};overflow:hidden;font-family:system-ui,sans-serif}
  .lab{position:absolute;top:0;height:36px;line-height:40px;width:960px;text-align:center;color:#7b8a86;font-size:14px;font-weight:500}
  .l{left:0}.r{left:960px}
  .crop{position:absolute;overflow:hidden;background:url(${url}) no-repeat;border-radius:10px}
  ${crop("a", orders.x, orders.y, orders.w, orders.h, orders.s, Math.round((960 - orders.w * orders.s) / 2), top)}
  ${crop("b", filled.x, filled.y, filled.w, filled.h, filled.s, Math.round((960 - filled.w * filled.s) / 2), top + Math.round(orders.h * orders.s) + gap)}
</style><body><div class="lab l">App</div><div class="lab r">Chain 133 · institution wallet</div>
<div class="crop" id="a"></div><div class="crop" id="b"></div></body></html>`;
}

async function compose() {
  const still = path.join(out, "explorer-still.png");
  await execFile("ffmpeg", ["-nostdin", "-v", "error", "-y", "-ss", String(STILL_AT), "-i", path.join(out, "explorer.mp4"), "-frames:v", "1", still]);
  const { w, h, x, y } = EXPLORER_CROP;
  await execFile("ffmpeg", ["-nostdin", "-v", "error", "-y", "-loop", "1", "-framerate", "30", "-i", path.join(out, "frame-bg.png"),
    "-loop", "1", "-framerate", "30", "-t", String(EXPLORER_SECONDS), "-i", still, "-i", path.join(out, "panel.mp4"), "-filter_complex",
    `[1:v]crop=${w}:${h}:${x}:${y},pad=960:964:0:${(964 - h) / 2}:color=0x${BG.slice(1)},setsar=1,fps=30[e];` +
    `[2:v]trim=duration=${PANEL_SECONDS},setpts=PTS-STARTPTS,setsar=1,fps=30[p];` +
    `[e][p]concat=n=2:v=1:a=0[r];[0:v][r]overlay=960:36:eof_action=pass,format=yuv420p[o]`, "-map", "[o]",
    "-t", String(EXPLORER_SECONDS + PANEL_SECONDS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-movflags", "+faststart", path.join(out, "institution-chain.mp4")]);
}

async function composeOnly() {
  const evPath = path.join(out, "institution-chain-evidence.json");
  const ev = JSON.parse(await fs.readFile(evPath, "utf8"));
  assert.equal(ev.tx, TX); assert.equal(ev.block, BLOCK); assert.equal(ev.status, "Success");
  assert(APP_PNG && require("node:fs").existsSync(APP_PNG), "APP_PNG required");
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN });
  try {
    const frame = await browser.newPage({ viewport: { width: 1920, height: 1000 } });
    await frame.setContent(framePage(APP_PNG));
    await frame.waitForTimeout(500);
    await frame.screenshot({ path: path.join(out, "frame-bg.png") });
  } finally { await browser.close(); }
  await compose();
  ev.markers = { explorerStart: 0, panelStart: EXPLORER_SECONDS, end: EXPLORER_SECONDS + PANEL_SECONDS, explorerStillAt: STILL_AT };
  await fs.writeFile(evPath, JSON.stringify(ev, null, 2) + "\n");
  console.log(JSON.stringify(ev.markers));
}

if (process.env.COMPOSE_ONLY === "1") {
  composeOnly().catch((e) => { console.error(e.stack || e); process.exit(1); });
} else (async () => {
  await fs.mkdir(out, { recursive: true });
  const chain = await readChain();
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN });
  const ev = { wallet: WALLET, tx: TX, block: BLOCK, rpc: RPC, balances: chain.rows, receiptStatus: chain.status, markers: {} };
  try {
    // Right 1: explorer tx page.
    const context = await browser.newContext({ viewport: VIEW, deviceScaleFactor: SCALE, locale: "en-US", timezoneId: "UTC" });
    await context.addInitScript(installRecordingPointer);
    const page = await context.newPage();
    page.setDefaultTimeout(60000);
    await page.goto("https://testnet-explorer.hskchain.net/tx/" + TX, { waitUntil: "domcontentloaded" });
    const success = page.getByText("Success", { exact: true }).first();
    await success.waitFor({ timeout: 90000 });
    const blockLink = page.getByRole("link", { name: String(BLOCK), exact: true }).first();
    await blockLink.waitFor();
    await page.evaluate(() => window.scrollTo(0, 300));
    await page.waitForTimeout(1200);
    const pointer = glider(page, { x: 420, y: 520 });
    await page.mouse.move(420, 520);
    const rec = await recordViewport(page, path.join(out, "explorer.mp4"), { scale: SCALE });
    try {
      await page.waitForTimeout(1200);
      await pointer.glideTo(success, { steps: 16, stepDelay: 30, dx: 40 });
      ev.status = await success.innerText();
      ev.blockText = await blockLink.innerText();
      assert.equal(ev.status, "Success");
      assert.equal(ev.blockText, String(BLOCK));
      await page.screenshot({ path: path.join(out, "explorer.png") });
      await page.waitForTimeout(EXPLORER_SECONDS * 1000 - 1200 - 16 * 30 - 200);
    } finally { await rec.finish(); }
    ev.bodyHasTx = (await page.locator("body").innerText()).includes(TX.slice(0, 10));
    // Right 2: balance panel.
    const panel = await browser.newPage({ viewport: VIEW, deviceScaleFactor: SCALE });
    await panel.setContent(panelPage(chain));
    const rec2 = await recordViewport(panel, path.join(out, "panel.mp4"), { scale: SCALE });
    try {
      await panel.screenshot({ path: path.join(out, "panel.png") });
      await panel.waitForTimeout(PANEL_SECONDS * 1000);
    } finally { await rec2.finish(); }
    // Left: label strips + cropped app stills.
    assert(APP_PNG && require("node:fs").existsSync(APP_PNG), "APP_PNG required");
    const frame = await browser.newPage({ viewport: { width: 1920, height: 1000 } });
    await frame.setContent(framePage(APP_PNG));
    await frame.waitForTimeout(500);
    await frame.screenshot({ path: path.join(out, "frame-bg.png") });
  } finally { await browser.close(); }
  await compose();
  ev.markers = { explorerStart: 0, panelStart: EXPLORER_SECONDS, end: EXPLORER_SECONDS + PANEL_SECONDS, explorerStillAt: STILL_AT };
  await fs.writeFile(path.join(out, "institution-chain-evidence.json"), JSON.stringify(ev, null, 2) + "\n");
  console.log(JSON.stringify({ balances: chain.rows, status: ev.status, block: ev.blockText }));
})().catch((e) => { console.error(e.stack || e); process.exit(1); });
