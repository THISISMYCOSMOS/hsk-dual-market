// Records the terminal scene (0:44-1:02) WITHOUT rerunning --live: it replays the real command line and the
// real JSON printed by the live run (LIVE_LOG, e.g. scratchpad/live_demo.log), checks it against
// reports/dual-market/retail-testnet-trade-demo.json, and labels the screen "recorded output of the live run".
// Also renders the closing card still. Sends no transaction and reads no wallet or key file.
// Usage: node scripts/demo/hackathon-133/capture-terminal.cjs LIVE_LOG OUT_DIR
const assert = require("node:assert/strict");
const { createRequire } = require("node:module");
const fs = require("node:fs/promises");
const path = require("node:path");
const { recordViewport } = require("./record.cjs");

const root = path.resolve(__dirname, "../../..");
const { chromium } = createRequire(path.join(root, "frontend/package.json"))("playwright");
const [, , logPath, outArg] = process.argv;
const out = path.resolve(outArg || path.join(root, ".runtime/optimarket-133/terminal"));
const VIEWPORT = { width: 1280, height: 667 };
const SCALE = 1.5;
const COMMAND = "python -m scripts.demo.retail_testnet --live --seller demo/trader --buyer demo/trader-2";
const KEYS = /^ {2}"(settlementTx|receiptStatus|block|route)":/;
const esc = (s) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);

function outputLines(raw) {
  const lines = raw.replace(/\r/g, "").trimEnd().split("\n");
  const rows = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const block = line.match(/^ {2}"(setupTxs|report)": [[{]$/);
    if (block) {
      // Collapse a nested block to one dim marker; every other line is shown verbatim.
      let j = i + 1;
      while (!/^ {2}[\]}],?$/.test(lines[j])) j++;
      const count = block[1] === "setupTxs" ? (lines.slice(i, j).join("").match(/"tx"/g) || []).length : null;
      rows.push({ text: `  "${block[1]}": … ${count != null ? count + " setup txs, " : ""}${j - i - 1} lines not shown …${lines[j].endsWith(",") ? "," : ""}`, dim: true });
      i = j;
      continue;
    }
    rows.push({ text: line, key: KEYS.test(line) });
  }
  return rows;
}

function terminalPage(rows) {
  return `<!doctype html><html lang="en"><meta charset="utf-8"><style>
  html,body{margin:0;height:100%;background:#0b0f14;}
  .win{position:absolute;inset:18px 26px 18px 26px;border:1px solid #2a3440;border-radius:10px;background:#0d1117;overflow:hidden;
       font:15.5px/1.42 "Cascadia Mono",Consolas,"Courier New",monospace;color:#d6dde6;}
  .bar{height:30px;display:flex;align-items:center;gap:7px;padding:0 12px;background:#161b22;border-bottom:1px solid #2a3440;font:13px system-ui,sans-serif;color:#9aa7b4}
  .bar i{width:11px;height:11px;border-radius:50%;background:#3a4450;display:inline-block}
  .bar span{margin-left:10px}
  .note{position:absolute;top:6px;right:14px;font:12.5px system-ui,sans-serif;color:#e8c46a;letter-spacing:.02em}
  pre{margin:0;padding:12px 18px;white-space:pre;}
  .p{color:#7ee0c3}.dim{color:#6b7785}.key{background:transparent;transition:background .5s,color .5s;border-radius:3px}
  .hl .key{background:#24452f;color:#f4fff8}
  .row{display:block;visibility:hidden}.row.on{visibility:visible}
  .caret{display:inline-block;width:8px;height:16px;background:#d6dde6;vertical-align:-2px;animation:b 1s steps(1) infinite}
  @keyframes b{50%{opacity:0}}
</style><body><div class="win"><div class="bar"><i></i><i></i><i></i><span>Terminal · repository root</span></div>
<div class="note">recorded output of the live run</div>
<pre id="t"><span class="row on"><span class="p">$ </span><span id="cmd"></span><span class="caret" id="caret"></span></span>${rows.map((r) =>
    `<span class="row${r.dim ? " dim" : ""}"><span class="${r.key ? "key" : ""}">${esc(r.text)}</span></span>`).join("")}<span class="row"><span class="p">$ </span></span></pre>
</div></body></html>`;
}

function closingPage() {
  return `<!doctype html><html lang="en"><meta charset="utf-8"><style>
  html,body{margin:0;height:100%;background:#101a18;color:#eef5f8;font-family:system-ui,sans-serif}
  .c{position:absolute;inset:0;display:grid;align-content:center;padding:0 110px}
  .mark{display:flex;align-items:center;gap:14px;color:#8de7d3;font-size:22px;font-weight:700;letter-spacing:.04em}
  h1{font-size:76px;margin:16px 0 26px;letter-spacing:-1.5px}
  dl{display:grid;grid-template-columns:max-content 1fr;gap:10px 28px;margin:0;font-size:22px}
  dt{color:#9edbce} dd{margin:0;font-family:Consolas,monospace}
</style><body><div class="c"><div class="mark">HASHKEY TESTNET 133</div><h1>OptiMarket</h1><dl>
  <dt>Settlement tx</dt><dd>0x4513400863a53b7d8d5a72d2479dfa47c33a6ab9c6f0cc26bd9836d36d21b999</dd>
  <dt>Block / status</dt><dd>36521165 / 1 (Success)</dd>
  <dt>Route</dt><dd>DIRECT_MATCH</dd>
</dl></div></body></html>`;
}

async function main() {
  assert(logPath, "Usage: capture-terminal.cjs LIVE_LOG OUT_DIR");
  const raw = await fs.readFile(logPath, "utf8");
  const live = JSON.parse(raw);
  const report = JSON.parse(await fs.readFile(path.join(root, "reports/dual-market/retail-testnet-trade-demo.json"), "utf8"));
  for (const key of ["settlementTx", "receiptStatus", "block", "route", "chainId"]) assert.deepEqual(live[key], report[key], key);
  assert.equal(live.receiptStatus, 1);
  assert.equal(live.chainId, 133);
  assert(!/private|secret|password|mnemonic|PRIVATE_KEY/i.test(raw), "Log must not contain secrets");
  const rows = outputLines(raw);
  await fs.mkdir(out, { recursive: true });
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN });
  const evidence = { source: path.basename(logPath), checkedAgainst: "reports/dual-market/retail-testnet-trade-demo.json",
    command: COMMAND, settlementTx: live.settlementTx, receiptStatus: live.receiptStatus, block: live.block, route: live.route,
    shownLines: rows.map((r) => r.text), markers: {} };
  try {
    const page = await browser.newPage({ viewport: VIEWPORT, deviceScaleFactor: SCALE });
    await page.setContent(terminalPage(rows));
    const recorder = await recordViewport(page, path.join(out, "terminal.mp4"), { scale: SCALE });
    const mark = (name) => { evidence.markers[name] = Number(recorder.time().toFixed(3)); };
    try {
      mark("start");
      await page.waitForTimeout(700);
      mark("typing");
      for (const ch of COMMAND) {
        await page.evaluate((ch) => { document.getElementById("cmd").textContent += ch; }, ch);
        await page.waitForTimeout(28);
      }
      mark("typed");
      await page.waitForTimeout(600);
      await page.evaluate(() => document.getElementById("caret").remove());
      mark("enter");
      const count = await page.locator(".row").count();
      for (let i = 1; i < count; i++) {
        await page.evaluate((i) => document.querySelectorAll(".row")[i].classList.add("on"), i);
        await page.waitForTimeout(45);
      }
      mark("output");
      await page.screenshot({ path: path.join(out, "terminal-output.png") });
      await page.waitForTimeout(2500);
      await page.evaluate(() => document.getElementById("t").classList.add("hl"));
      await page.waitForTimeout(600);
      mark("highlight");
      await page.screenshot({ path: path.join(out, "terminal-highlight.png") });
      await page.waitForTimeout(9000);
      mark("end");
    } finally {
      await recorder.finish();
    }
    const card = await browser.newPage({ viewport: VIEWPORT, deviceScaleFactor: SCALE });
    await card.setContent(closingPage());
    await card.screenshot({ path: path.join(out, "closing.png") });
  } finally {
    await browser.close();
  }
  await fs.writeFile(path.join(out, "terminal-evidence.json"), JSON.stringify(evidence, null, 2) + "\n");
  console.log(JSON.stringify(evidence.markers));
}

main().catch((error) => { console.error(error.stack || error); process.exitCode = 1; });
