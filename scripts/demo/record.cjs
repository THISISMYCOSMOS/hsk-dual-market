// Capture an edited, three-minute walkthrough from a running disposable fork.
const { createRequire } = require("node:module");
const { resolve, join } = require("node:path");
const {
  mkdtempSync,
  writeFileSync,
  readFileSync,
  mkdirSync,
  existsSync,
} = require("node:fs");
const { tmpdir } = require("node:os");
const { execFileSync } = require("node:child_process");
const root = resolve(__dirname, "../.."),
  local = createRequire(join(root, "frontend/package.json"));
const { chromium } = local("playwright"),
  { expect } = local("@playwright/test");
const { createPublicClient, http, parseAbi, getAddress } = local("viem");
const dual = process.argv.includes("--dual");
const base = "http://127.0.0.1:" + (process.env.HSK_FORK_UI_PORT || "5189");
const rpc = "http://127.0.0.1:8754";
const client = createPublicClient({ transport: http(rpc) });
const tokenABI = parseAbi([
  "function balanceOf(address) view returns (uint256)",
]);
async function json(path) {
  const response = await fetch(base + "/engine" + path);
  if (!response.ok) throw Error("API unavailable " + response.status);
  return response.json();
}
async function main() {
  const manifest = await json("/integration/fork");
  if ((await client.getChainId()) !== 31337 || manifest.chainId !== 31337)
    throw Error("isolated Anvil fork required");
  const [seller, buyer] = manifest.wallets;
  const [w, u] = [
    "0xb210d2120d57b758ee163cffb43e73728c471cf1",
    "0xf1b50ed67a9e2cc94ad3c477779e2d4cbfff9029",
  ];
  const balance = (token, actor) =>
    client.readContract({
      address: token,
      abi: tokenABI,
      functionName: "balanceOf",
      args: [actor],
    });
  const amounts = () =>
    Promise.all([
      balance(w, seller),
      balance(u, seller),
      balance(w, buyer),
      balance(u, buyer),
    ]);
  const before = await amounts();
  const dir = mkdtempSync(join(tmpdir(), "hsk-film-"));
  const chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
  const browser = await chromium.launch({
    executablePath:
      process.env.CHROME_BIN || (existsSync(chrome) ? chrome : undefined),
  });
  const scenes = [];
  try {
    async function scene(page, seconds, caption) {
      await page.evaluate((text) => {
        const b = document.createElement("div");
        b.id = "film-caption";
        b.textContent = text;
        b.style.cssText =
          "position:fixed;bottom:0;left:0;right:0;z-index:9999;padding:15px 34px;background:#091521f5;color:white;font:600 18px/1.45 -apple-system,sans-serif;border-top:2px solid #6be1c5;pointer-events:none";
        document.body.append(b);
      }, caption);
      const filename = join(dir, String(scenes.length) + ".png");
      await page.screenshot({ path: filename, animations: "disabled" });
      await page.locator("#film-caption").evaluate((e) => e.remove());
      scenes.push({ filename, seconds });
    }
    async function makePage(actor) {
      const page = await browser.newPage({
        viewport: { width: 1440, height: dual ? 810 : 960 },
        deviceScaleFactor: 1,
      });
      await page.exposeFunction(
        "localForkRPC",
        async ({ method, params = [] }) => {
          if (method === "eth_accounts" || method === "eth_requestAccounts")
            return [actor];
          if (method === "eth_sendTransaction") {
            const tx = params[0];
            if (
              tx.from.toLowerCase() !== actor.toLowerCase() ||
              ![w, u].includes(tx.to.toLowerCase()) ||
              tx.data.slice(0, 10) !== "0x095ea7b3" ||
              getAddress("0x" + tx.data.slice(34, 74)) !==
                getAddress(manifest.contract)
            )
              throw Error("only fixture token approvals for this contract");
          } else if (method === "eth_signTypedData_v4") {
            const t =
              typeof params[1] === "string" ? JSON.parse(params[1]) : params[1];
            if (
              params[0].toLowerCase() !== actor.toLowerCase() ||
              Number(t.domain.chainId) !== 31337 ||
              !["SandboxOrder", "Order", "Cancel"].includes(t.primaryType)
            )
              throw Error("bad local signature");
          } else if (
            ![
              "eth_chainId",
              "eth_call",
              "eth_getCode",
              "eth_getBlockByNumber",
              "eth_getTransactionReceipt",
              "eth_blockNumber",
              "eth_getBalance",
              "eth_getTransactionByHash",
              "eth_estimateGas",
              "eth_gasPrice",
              "eth_maxPriorityFeePerGas",
              "eth_feeHistory",
            ].includes(method)
          )
            throw Error("unsupported local method: " + method);
          if ((await client.getChainId()) !== 31337)
            throw Error("fork disconnected");
          return client.request({ method, params });
        },
      );
      await page.addInitScript(() => {
        window.ethereum = {
          request: (r) => window.localForkRPC(r),
          on: () => {},
          removeListener: () => {},
        };
      });
      await page.goto(base + "/#Demo%20Mode");
      await page.getByRole("button", { name: "Connect wallet" }).click();
      await expect(page.locator(".wallet")).toContainText("31337");
      return page;
    }
    const a = await makePage(seller),
      b = await makePage(buyer);
    if (!dual) {
      await a.getByRole("link", { name: "Analytics & Verification" }).click();
      await expect(
        a.getByRole("heading", { name: "WHSK / USDT · 30-day volume" }),
      ).toBeVisible();
      await scene(
        a,
        16,
        "HSKSwap WHSK/USDT · 30-day observations and simulated order scenarios",
      );
      await a.getByRole("link", { name: "Demo Mode" }).click();
    }
    async function order(page, side, size, price, hybrid, record) {
      const form = page
        .locator("section")
        .filter({ has: page.getByRole("heading", { name: "Signed local order" }) });
      await form.getByLabel("Side").selectOption(side);
      await form.getByLabel("Quantity (WHSK)", { exact: true }).fill(size);
      await form.getByLabel("Limit price").fill(price);
      await form
        .getByLabel("Time in force")
        .selectOption(hybrid ? "IMMEDIATE" : "LIMIT");
      await form.getByLabel("Route remaining quantity to DEX").setChecked(hybrid);
      await form.getByLabel("Allow partial fills").setChecked(false);
      await form.getByRole("button", { name: "Review order" }).click();
      await expect(form.getByText("Settlement contract ", { exact: false })).toBeVisible({
        timeout: 20000,
      });
      if (record) await scene(page, 14, record);
      const approval = form.getByRole("button", { name: "Approve spending limit" });
      if (await approval.count()) await approval.click();
      const submit = form.getByRole("button", { name: "Sign & place order" });
      await expect(submit).toBeEnabled({ timeout: 30000 });
      if (hybrid)
        await scene(
          page,
          13,
          "Local chain 31337 · capped token allowance and separate policy and settlement signatures",
        );
      await submit.click();
      await expect(form.getByRole("status")).toContainText("Registered", {
        timeout: 45000,
      });
      return (await form.getByRole("status").textContent()).match(
        /0x[0-9a-fA-F]{64}/,
      )[0];
    }
    if (dual) {
      await order(b, "BUY", "600", "0.084", false, "");
      await a.goto(base);
      await a.getByRole("button", { name: "Quote preview" }).click();
      await a.getByRole("button", { name: "Details" }).click();
      await a.getByLabel("Market data").selectOption("replay");
      await a.getByLabel("Close details").click();
      await a.getByRole("button", { name: "Auto Trade" }).click();
      await expect(a.getByText("+0.28894", { exact: true })).toBeVisible();
      await scene(
        a,
        5,
        "Historical replay · pre-fee estimates at block 30,592,078",
      );
      await a.getByRole("button", { name: "Details" }).click();
      await a.getByLabel("Market data").selectOption("fork");
      await a.getByLabel("Close details").click();
      await a.getByRole("button", { name: "Auto Trade" }).click();
      await expect(a.getByRole("status")).toHaveText("✓ Confirmed", {
        timeout: 60000,
      });
      await expect(a.locator(".route-bar")).toHaveText("60%40%");
      const rows = await json("/executions");
      const receipt = rows.find((r) => r.status === "FORK_CONFIRMED")?.receipt;
      if (!receipt) throw Error("Missing fork receipt");
      const chain = await client.getTransactionReceipt({
        hash: receipt.transactionHash,
      });
      const after = await amounts();
      if (
        chain.status !== "success" ||
        before[0] - after[0] !== 1000n * 10n ** 18n ||
        after[2] - before[2] !== 600n * 10n ** 18n
      )
        throw Error("Unexpected final balances");
      const traceFile = process.env.HSK_FILM_TRACE;
      const output = join(root, ".runtime/reports/dual-market");
      mkdirSync(output, { recursive: true });
      if (traceFile) {
        const events = readFileSync(traceFile, "utf8").split("\n")
          .filter(line => line.startsWith('{"time"')).map(line => JSON.parse(line));
        const confirmed = events.find(e => e.event === "TRANSACTION_CONFIRMED" && e.tx_hash === receipt.transactionHash);
        if (!confirmed) throw Error("Missing correlated backend receipt");
        const rows = events.filter(e => e.trace_id === confirmed.trace_id);
        const terminal = await browser.newPage({ viewport: {width:1440,height:810} });
        await terminal.setContent('<body style="background:#141921;color:#dbebee;padding:30px;font:19px monospace"><h1>Agent Execution Trace</h1><p></p><pre style="white-space:pre-wrap;line-height:1.6"></pre></body>');
        await terminal.locator("p").evaluate((el,id)=>el.textContent=id, confirmed.trace_id);
        await terminal.locator("pre").evaluate((el,lines)=>el.textContent=lines, rows.slice(-16).map(e =>
          e.time.slice(11,23)+"  "+e.event+"  "+[e.route,e.reason,e.total,e.tx_hash,e.gas_used].filter(v=>v!=null).join(" ")
        ).join("\n"));
        await scene(terminal, 9, "Local HSK fork · backend events for this signed order");
        await terminal.close();
        writeFileSync(join(output,"execution.jsonl"),rows.map(e=>JSON.stringify(e)).join("\n")+"\n");
      }
      await a.screenshot({
        path: join(output, "fork-confirmed.png"),
        animations: "disabled",
      });
      writeFileSync(
        join(output, "browser-fork.json"),
        JSON.stringify(
          {
            source: "FORK_SIMULATION",
            anchor: manifest.anchor,
            receipt,
            balancesBefore: before.map(String),
            balancesAfter: after.map(String),
            realizedSavings: null,
          },
          null,
          2,
        ),
      );
      await scene(
        a,
        8,
        "Confirmed on local HSK fork · 600 WHSK direct + 400 WHSK on HSKSwap",
      );
      await a
        .getByRole("button", { name: "Institutional", exact: true })
        .click();
    await a.getByRole("button", { name: "Venue execution", exact: true }).click();
      await a.getByRole("button", { name: "Quote preview" }).click();
      await a.getByLabel("Trading asset").selectOption("USD");
      await a.getByRole("button", { name: "Sell", exact: true }).click();
      await a.getByRole("button", { name: "Auto Trade" }).click();
      await expect(a.getByRole("status")).toHaveText("Route Found");
      await scene(
        a,
        8,
        "Sell 10,000 USD for HKD · savings after modeled costs · standing orders",
      );
      await a.getByRole("button", { name: "Buy", exact: true }).click();
      await a.getByLabel("Trading asset").selectOption("WETH");
      await a.getByLabel("Settlement currency").selectOption("USD");
      await a.getByRole("button", { name: "Auto Trade" }).click();
      await expect(a.getByRole("status")).toHaveText("Route Found");
      await scene(
        a,
        6,
        "Buy 1 WETH with USD · institution + market maker · synthetic quotes",
      );
      writeMovie(output);
      return;
    }
    const buyerId = await order(
      b,
      "BUY",
      "600",
      "0.084",
      false,
      "Buyer B signs a 600 WHSK exact-output order",
    );
    await b.getByRole("link", { name: "Orderbook" }).click();
    await expect(
      b.getByRole("cell", { name: "OPEN", exact: true }).first(),
    ).toBeVisible();
    await scene(
      b,
      12,
      "Standing order · original size, remaining quantity, expiry and status",
    );
    const sellerId = await order(
      a,
      "SELL",
      "1000",
      "0.079",
      true,
      "Seller A signs a 1,000 WHSK exact-input order and permits routing the remainder to the DEX",
    );
    await a.getByRole("link", { name: "Agent Activity" }).click();
    await expect(
      a.getByRole("heading", { name: "RECONCILIATION" }).first(),
    ).toBeVisible({ timeout: 50000 });
    await scene(
      a,
      16,
      "Execution events · candidate evaluation, simulation, settlement and reconciliation",
    );
    const executions = await json("/executions");
    const e = executions.find(
      (e) =>
        e.status === "FORK_CONFIRMED" &&
        e.receipt?.participants.some((p) => p.orderId === sellerId),
    );
    if (!e || !e.receipt.participants.some((p) => p.orderId === buyerId))
      throw Error("paired fork receipt missing");
    const comparison = (await json("/executions/" + e.id + "/comparison"))
      .comparison;
    if (
      comparison.selected.kind !== "HYBRID_MATCH" ||
      comparison.selected.dexFixed !== String(400n * 10n ** 18n)
    )
      throw Error("hybrid route mismatch");
    const chainReceipt = await client.getTransactionReceipt({
      hash: e.receipt.transactionHash,
    });
    const after = await amounts();
    if (
      chainReceipt.status !== "success" ||
      String(chainReceipt.gasUsed) !== e.receipt.gasUnits ||
      chainReceipt.to.toLowerCase() !== manifest.contract.toLowerCase() ||
      before[0] - after[0] !== 1000n * 10n ** 18n ||
      after[2] - before[2] !== 600n * 10n ** 18n
    )
      throw Error("on-chain reconciliation failed");
    await a.getByRole("link", { name: "Execution History" }).click();
    await expect(
      a.getByText(e.receipt.transactionHash, { exact: false }).first(),
    ).toBeVisible();
    await scene(
      a,
      20,
      "Fork receipt · 600 WHSK direct and 400 via HSKSwap, reconciled against token balances",
    );
    await a
      .getByRole("button", { name: "Participant costs and routes" })
      .first()
      .click();
    const chosen = a
      .locator("details")
      .filter({ has: a.locator("summary").filter({ hasText: "HYBRID_MATCH" }) })
      .first();
    await chosen.locator("summary").click();
    await chosen.scrollIntoViewIfNeeded();
    await scene(
      a,
      17,
      "Same-size DEX benchmark and per-user cost ceilings · estimated savings depend on the cost assumptions",
    );
    const filter = a.getByLabel("Settlement route");
    await filter.selectOption("no_trade");
    await filter.scrollIntoViewIfNeeded();
    await scene(
      a,
      15,
      "Contract replay · an uneconomic order moves no tokens; verification still consumes gas",
    );
    await filter.selectOption("fallback");
    await scene(
      a,
      15,
      "Archived contract replay · signed DEX permissions and unmeasured L1 costs",
    );
    await filter.selectOption("multi");
    await scene(
      a,
      14,
      "Contract replay · per-order token movements and the fork transaction hash",
    );
    await a.getByRole("link", { name: "Analytics & Verification" }).click();
    await scene(
      a,
      14,
      "One HSK pool and one execution agent · monthly profit and multi-solver performance are unmeasured",
    );
    const evidence = {
      source: "FORK_SIMULATION",
      fixture: "ephemeral local test wallets",
      contract: manifest.contract,
      operator: manifest.operator,
      anchor: manifest.anchor,
      orderIds: [sellerId, buyerId],
      route: comparison.selected.kind,
      gasUsed: e.receipt.gasUnits,
      block: String(chainReceipt.blockNumber),
      blockHash: chainReceipt.blockHash,
      txHash: e.receipt.transactionHash,
      dexWHSK: comparison.selected.dexFixed,
      participants: e.receipt.participants,
      balancesRaw: {
        before: before.map(String),
        after: after.map(String),
        fields: ["sellerWHSK", "sellerUSDT", "buyerWHSK", "buyerUSDT"],
      },
      realizedSavings: null,
    };
    const output = join(root, ".runtime/reports/browser");
    mkdirSync(output, { recursive: true });
    writeFileSync(
      join(output, "browser-fork.json"),
      JSON.stringify(evidence, null, 2) + "\n",
    );
    writeMovie(output);
    function writeMovie(output) {
      const concat =
        scenes
          .map((s) => "file '" + s.filename + "'\nduration " + s.seconds)
          .join("\n") +
        "\nfile '" +
        scenes.at(-1).filename +
        "'\n";
      writeFileSync(join(dir, "shots.txt"), concat);
      const length = scenes.reduce((n, s) => n + s.seconds, 0);
      execFileSync("ffmpeg", [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        join(dir, "shots.txt"),
        "-vf",
        "fps=12,format=yuv420p",
        "-t",
        String(length),
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "21",
        "-movflags",
        "+faststart",
        join(output, "fork-demo.mp4"),
      ]);
      console.log(
        "Browser → two signatures → Agent B → C Settlement → HSKSwap fork → reconciled UI; video seconds",
        length,
      );
    }
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
