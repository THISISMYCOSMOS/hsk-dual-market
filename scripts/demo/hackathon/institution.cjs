const assert = require("node:assert/strict");
const { spawn, execFileSync } = require("node:child_process");
const { once } = require("node:events");
const { createHash, randomBytes } = require("node:crypto");
const { existsSync } = require("node:fs");
const fs = require("node:fs/promises");
const { createRequire } = require("node:module");
const { createServer } = require("node:net");
const { dirname, resolve } = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");
const { recordViewport } = require("./record.cjs");

const root = resolve(__dirname, "../../..");
const load = createRequire(resolve(root, "frontend/package.json"));
const { chromium, expect } = load("@playwright/test");
const { keccak256, stringToHex } = load("viem");
const { generatePrivateKey, privateKeyToAccount } = load("viem/accounts");
const sodium = load("libsodium-wrappers");
const python = resolve(root, ".runtime/venv/bin/python");
const scope = "isolated-hackathon-institution";
const chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const output = resolve(process.argv[2] || "/private/tmp/hsk-hackathon/institution");
const sha = (value) => createHash("sha256").update(value).digest("hex");
const randomHex = () => randomBytes(32).toString("hex");

async function freePorts(count) {
  const sockets = [];
  try {
    for (let n = 0; n < count; n++) {
      const socket = createServer();
      sockets.push(socket);
      socket.listen(0, "127.0.0.1");
      await once(socket, "listening");
    }
    return sockets.map((socket) => socket.address().port);
  } finally {
    await Promise.all(sockets.map((socket) => new Promise((done) => socket.close(done))));
  }
}

async function serviceReady(url, service) {
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline && service.exitCode === null) {
    try {
      const response = await fetch(url, { signal: AbortSignal.timeout(2000) });
      if (response.ok) return;
    } catch {}
    await sleep(150);
  }
  throw Error(`Isolated workspace failed to start (${new URL(url).pathname}).`);
}

const actor = (label, balances) => ({
  label, balances, account: privateKeyToAccount(generatePrivateKey()), token: randomHex(),
});

function receiptMetrics(fill) {
  assert.equal(fill.cashDelta, fill.gross - fill.cost);
  return {
    fillLots: fill.lots,
    sellerNetMicroUSDT: fill.cashDelta,
    grossMicroUSDT: fill.gross,
    costsMicroUSDT: fill.cost,
    serviceFeeMicroUSDT: fill.fee,
    improvementMicroUSDT: fill.improvement,
    weightedSettlementPriceUSDT: (fill.gross / (fill.lots * 1000000)).toFixed(12).replace(/0+$/, ""),
  };
}

function installCapturePointer() {
  const pointer = document.createElement("div");
  pointer.setAttribute("aria-hidden", "true");
  Object.assign(pointer.style, {
    position: "fixed", top: "0", left: "0", width: "18px", height: "24px",
    zIndex: "2147483647", pointerEvents: "none", visibility: "hidden",
    background: "#f7fafd",
    clipPath: "polygon(0 0, 0 82%, 30% 57%, 55% 100%, 70% 90%, 46% 53%, 92% 53%)",
  });
  addEventListener("DOMContentLoaded", () => document.body.append(pointer), { once: true });
  addEventListener("pointermove", (event) => {
    pointer.style.transform = "translate(" + event.clientX + "px, " + event.clientY + "px)";
    pointer.style.visibility = "visible";
  }, { passive: true });
}

async function captureLocalOrder(openPage, uiBase, engineBase) {
  const seller = await openPage();
  const buyer = await openPage();
  const quantity = "100";
  const limitPrice = "0.20";
  const path = "/engine/institutional/preorders";
  const post = (response) => new URL(response.url()).pathname === path && response.request().method() === "POST";
  const entry = (page) => page.getByRole("region", { name: "Order entry", exact: true });
  const orderButton = (page) => entry(page).getByRole("button", { name: "Place order", exact: true });
  async function openDesk(page) {
    await page.goto(uiBase);
    await page.getByRole("button", { name: "Institutional", exact: true }).click();
    await expect(entry(page).getByRole("heading", { name: "HSK / USD" })).toBeVisible();
  }
  async function accepted(response, side) {
    assert.equal(response.status(), 200, side + " native institutional submit");
    const body = response.request().postDataJSON();
    assert.deepEqual(Object.keys(body), ["ciphertext"]);
    assert.match(body.ciphertext, /^[a-f0-9]+$/);
    const authorization = await response.request().headerValue("authorization");
    assert.match(authorization, /^Bearer /);
    const receipt = await response.json();
    assert.deepEqual(receipt.result, { side, asset: "HSK", unit: "USD", amount: Number(quantity) });
    return { receipt, authorization };
  }
  function receiptState(receipt) {
    return {
      status: receipt.status, limitPrice: receipt.limitPrice,
      filledQuantity: receipt.filledQuantity, remainingQuantity: receipt.remainingQuantity,
      fills: receipt.fills,
    };
  }

  try {
    await seller.addInitScript(installCapturePointer);
    await openDesk(buyer);
    await entry(buyer).getByLabel("HSK quantity").fill(quantity);
    await entry(buyer).getByLabel(/Maximum purchase price/).fill("0.21");
    await openDesk(seller);
    await seller.bringToFront();
    const sell = entry(seller).getByRole("button", { name: "Sell", exact: true });
    const amount = entry(seller).getByLabel("HSK quantity");
    const limit = entry(seller).getByLabel(/Minimum sale price/);
    const history = seller.getByRole("region", { name: "Your orders", exact: true });
    const frames = { accepted: "entry-accepted.png", filled: "entry-filled.png" };
    const timings = {};
    let cursor = { x: 1220, y: 90 };
    async function move(target) {
      const bounds = await target.boundingBox();
      assert(bounds, "Order control must be visible");
      const from = cursor;
      cursor = { x: bounds.x + bounds.width / 2, y: bounds.y + bounds.height / 2 };
      for (let index = 1; index <= 14; index++) {
        const fraction = index / 14;
        const progress = fraction * fraction * (3 - 2 * fraction);
        await seller.mouse.move(from.x + (cursor.x - from.x) * progress, from.y + (cursor.y - from.y) * progress);
        await sleep(22);
      }
    }
    const click = () => seller.mouse.click(cursor.x, cursor.y, { delay: 65 });
    const selectAll = process.platform === "darwin" ? "Meta+A" : "Control+A";
    const videoName = "entry.mp4";
    const video = await recordViewport(seller, resolve(output, videoName));
    const mark = (label) => { timings[label] = Number(video.time().toFixed(3)); };
    try {
      mark("entryStart");
      await move(sell);
      await sleep(290);
      await click();
      await expect(sell).toHaveAttribute("aria-pressed", "true");
      mark("sellSelected");
      await sleep(450);

      await move(amount);
      await click();
      await amount.press(selectAll);
      await amount.press("Backspace");
      await sleep(440);
      await amount.pressSequentially(quantity, { delay: 250 });
      await expect(amount).toHaveValue(quantity);
      mark("quantityEntered");
      await sleep(450);

      await move(limit);
      await click();
      await limit.press(selectAll);
      await limit.press("Backspace");
      await sleep(450);
      mark("priceTyping");
      await limit.pressSequentially(limitPrice, { delay: 280 });
      await expect(limit).toHaveValue(limitPrice);
      mark("priceEntered");
      await sleep(780);

      await move(orderButton(seller));
      await sleep(520);
      const sellerPost = seller.waitForResponse(post);
      mark("placeClick");
      await click();
      const { receipt: before, authorization } = await accepted(await sellerPost, "Sell");
      assert.equal(before.status, "OPEN");
      assert.equal(before.remainingQuantity, quantity);
      assert.equal(before.filledQuantity, "0");
      assert.equal(Number(before.limitPrice), Number(limitPrice));
      await expect(history.getByText("Pending", { exact: true })).toBeVisible();
      mark("accepted");
      await seller.screenshot({ path: resolve(output, frames.accepted), caret: "hide" });
      await sleep(1450);

      const [buyerResponse] = await Promise.all([buyer.waitForResponse(post), orderButton(buyer).click()]);
      const { receipt: counterparty } = await accepted(buyerResponse, "Buy");
      assert.equal(counterparty.status, "FILLED");
      mark("peerArrival");
      await expect(history.getByText("Matched", { exact: true })).toBeVisible();
      mark("filledVisible");
      await history.getByText("Order details", { exact: true }).click();
      await expect(history.getByText("100 HSK at 0.2 USD · Total 20 USD", { exact: true })).toBeVisible();
      await seller.screenshot({ path: resolve(output, frames.filled), caret: "hide" });
      const sameOrder = await fetch(engineBase + "/institutional/preorders", { headers: { Authorization: authorization } });
      assert.equal(sameOrder.status, 200);
      const after = await sameOrder.json();
      assert.equal(after.status, "FILLED");
      assert.equal(after.filledQuantity, quantity);
      assert.equal(after.remainingQuantity, "0");
      assert.deepEqual(after.result, before.result);
      assert.deepEqual(after.fills, counterparty.fills);
      await sleep(1500);
      return {
        video: videoName, frames, timestamps: timings,
        market: "HSK / USD", quantity, limitPrice, visibleFilledStatus: "Matched",
        orderFingerprint: sha(authorization.slice(7)).slice(0, 10),
        before: receiptState(before), after: receiptState(after),
        browserEncryptedPosts: 2,
      };
    } finally {
      await video.finish();
    }
  } finally {
    await Promise.all([seller.context().close(), buyer.context().close()]);
  }
}

async function run() {
  await sodium.ready;
  await fs.mkdir(output, { recursive: true });
  const instance = await fs.mkdtemp(resolve(dirname(output), ".institution-work-"));
  const children = [];
  let browser;
  try {
    const [enginePort, institutionPort, vitePort] = await freePorts(3);
    const uiBase = `http://127.0.0.1:${vitePort}`;
    const institutionBase = `http://127.0.0.1:${institutionPort}`;
    const engineBase = `http://127.0.0.1:${enginePort}`;
    const primary = actor("Submitting institution", { WHSK: 110000, WETH: 100 });
    const institution = actor("Authorized institution", { USDT: 30000000000 });
    const maker = actor("Authorized market maker", { USDT: 30000000000 });
    const single = actor("Authorized single-route institution", { USDT: 30000000000 });
    const outsider = actor("Unapproved institution", { USDT: 30000000000 });
    const actors = [primary, institution, maker, single, outsider];
    const config = {
      scope, legCost: 1000, operatorCost: 2000, minimumProfit: 0,
      principals: Object.fromEntries(actors.map(({ token, account }) => [sha(token), { owner: account.address, role: "trader" }])),
      balances: Object.fromEntries(actors.map(({ account, balances }) => [account.address, balances])),
    };
    const keyPath = resolve(instance, "key");
    const configPath = resolve(instance, "config.json");
    const ledgerPath = resolve(instance, "private.db");
    await fs.writeFile(keyPath, randomHex(), { mode: 0o600 });
    await fs.writeFile(configPath, JSON.stringify(config), { mode: 0o600 });

    function start(command, args, env, cwd = root) {
      const child = spawn(command, args, { cwd, env: { ...process.env, ...env }, stdio: "ignore" });
      const stopped = Promise.race([once(child, "exit"), once(child, "error")]).catch(() => {});
      children.push({ child, stopped });
      return child;
    }
    const engine = start(python, ["-c", "import sys, uvicorn; from backend.app.api.main import create_app; uvicorn.run(create_app(mode='MOCK', run_worker=False), host='127.0.0.1', port=int(sys.argv[1]), access_log=False)", String(enginePort)], {
      HSK_NETWORK: "MOCK", HSK_ACTION_MODE: "SIMULATION",
      HSK_ENGINE_DB: "sqlite:///" + resolve(instance, "engine.db"),
      HSK_ORDER_LOG: resolve(instance, "engine.log"),
      HSK_PRIVATE_PREORDER_KEY: randomHex(),
    });
    const privateService = start(python, ["-m", "uvicorn", "backend.app.institutional.service:create_app", "--factory", "--host", "127.0.0.1", "--port", String(institutionPort), "--no-access-log"], {
      HSK_INSTITUTION_CONFIG: configPath, HSK_INSTITUTION_KEY_FILE: keyPath, HSK_INSTITUTION_DB: ledgerPath,
    });
    const vite = start(resolve(root, "frontend/node_modules/.bin/vite"), ["--host", "127.0.0.1", "--port", String(vitePort)], {
      AGENT_A_ROOT: "", AGENT_B_API: engineBase, HSK_PRIVATE_PORT: String(institutionPort), HSK_VITE_PORT: String(vitePort),
    }, resolve(root, "frontend"));
    await Promise.all([serviceReady(engineBase + "/health", engine), serviceReady(institutionBase + "/health", privateService), serviceReady(uiBase, vite)]);

    const operations = [];
    async function api(path, who, payload, expected = 200) {
      const method = payload === undefined ? "GET" : "POST";
      const kind = path.replace(/\/orders\/0x[a-f\d]{64}/, "/orders/{owned}");
      operations.push({ method, kind });
      const response = await fetch(institutionBase + path, {
        method,
        headers: who ? { Authorization: "Bearer " + who.token, "Content-Type": "application/json" } : {},
        body: payload === undefined ? undefined : JSON.stringify(payload),
      });
      assert.equal(response.status, expected, `${method} ${kind}`);
      return response.json();
    }

    async function register(who, peers, side, lots, price, asset = "WHSK", minimumRemainingLots = 0) {
      const session = await api("/session", who);
      assert.equal(session.scope, scope);
      const order = {
        scope, owner: who.account.address, account: who.account.address, asset, side, lots,
        limitMicroUSDTPerLot: price, maxCost: 20000, maxFee: 10000, minimumImprovement: 1,
        minimumRemainingLots, approvedPeers: peers.map(({ account }) => account.address).sort(),
        partial: false, expiry: Math.floor(Date.now() / 1000) + 1800,
        nonce: "0x" + randomHex(), salt: "0x" + randomHex(), settlement: "MOCK",
        benchmark: "SIGNED_LIMIT", autoMatch: true,
      };
      const canonical = JSON.stringify(order, Object.keys(order).sort());
      const digest = keccak256(stringToHex("HSK Private Mandate v1\0" + canonical));
      const signature = await who.account.signMessage({ message: { raw: digest } });
      const packed = sodium.crypto_box_seal(JSON.stringify({ order, signature }), sodium.from_hex(session.publicKey));
      const result = await api("/orders/encrypted", who, { ciphertext: sodium.to_hex(packed) });
      assert.equal(result.orderId, digest);
      return result.orderId;
    }

    // Seed only opposite-side orders. The unauthorized full-size order has a better headline price.
    const splitInstitution = await register(institution, [primary], "BUY", 60000, 90000);
    const splitMaker = await register(maker, [primary], "BUY", 40000, 95000);
    const alternative = await register(single, [primary], "BUY", 100000, 83000);
    const unapproved = await register(outsider, [primary], "BUY", 100000, 120000);
    browser = await chromium.launch({ executablePath: process.env.CHROME_BIN || (existsSync(chrome) ? chrome : undefined) });
    const externalRequests = [];
    async function openPage() {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
      await context.route((url) => url.origin !== uiBase && /^https?:/.test(url.protocol), (route) => {
        externalRequests.push(new URL(route.request().url()).origin);
        return route.abort();
      });
      return context.newPage();
    }
    const localOrder = await captureLocalOrder(openPage, uiBase, engineBase);
    const page = await openPage();
    page.on("request", (request) => {
      const path = new URL(request.url()).pathname;
      if (path.startsWith("/institution-api/")) {
        operations.push({ method: request.method(), kind: path.replace(/\/orders\/0x[a-f\d]{64}/, "/orders/{owned}") });
      }
    });
    await page.goto(uiBase);
    await page.getByRole("button", { name: "Institutional", exact: true }).click();
    await page.getByRole("button", { name: "Account", exact: true }).click();
    await page.getByRole("button", { name: "Connect account", exact: true }).click();
    await page.getByLabel("Access token").fill(primary.token);
    await page.getByRole("button", { name: "Connect session", exact: true }).click();
    const panel = page.getByRole("region", { name: "Institution account management" });
    await expect(panel).toBeVisible();
    const health = await Promise.all([fetch(engineBase + "/health").then((r) => r.json()), api("/health")]);
    assert.equal(health[0].network, "MOCK");
    assert.deepEqual(health[1], { status: "ok", settlement: "MOCK" });

    async function loadRedactedOrder(id) {
      // Set the real React input and submit its existing form while the hash stays hidden.
      await panel.getByLabel("Order ID", { exact: true }).evaluate((input, value) => {
        const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
        setValue.call(input, value);
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }, id);
      await panel.locator("form.inst-order-lookup").evaluate((form) => form.requestSubmit());
    }

    async function redact() {
      await page.addStyleTag({ content: `
        .inst-id { visibility: hidden !important; }
        .inst-order-lookup, label:has(select[aria-label="Recent orders"]),
        .inst-management .trade-card .inst-facts, .inst-management .trade-card .inst-metric,
        .inst-management .order-assistant [aria-label="Live order status"] {
          display: none !important;
        }
      ` });
      await panel.scrollIntoViewIfNeeded();
      await page.evaluate(() => document.activeElement?.blur());
    }
    async function capture(name, action) {
      const video = await recordViewport(page, resolve(output, name + ".mp4"));
      try {
        const timestamps = await action(video);
        await page.screenshot({ path: resolve(output, name + ".png"), animations: "disabled", caret: "hide" });
        await sleep(1800);
        return timestamps;
      } finally {
        await video.finish();
      }
    }
    await redact();
    let case4;
    const immediateTimestamps = await capture("case4", async (video) => {
      await expect(panel.getByRole("heading", { name: "Account orders" })).toBeVisible();
      await page.screenshot({ path: resolve(output, "case4-start.png"), animations: "disabled", caret: "hide" });
      await sleep(1150);
      case4 = await register(primary, [institution, maker, single], "SELL", 100000, 80000, "WHSK", 10000);
      const encryptedOrderAccepted = video.time();
      await loadRedactedOrder(case4);
      await expect(panel.getByText("Filled", { exact: true })).toBeVisible();
      await expect(panel.getByRole("heading", { name: "Fill receipt" })).toBeVisible();
      await panel.scrollIntoViewIfNeeded();
      return { encryptedOrderAccepted, filledVisible: video.time() };
    });
    const outcome4 = await api(`/orders/${case4}`, primary);
    assert.equal(outcome4.status, "FILLED", "Approved Case 4 split");
    const plannedTrade4 = outcome4.fills[0].tradeId;
    for (const [party, id, quantity] of [[institution, splitInstitution, 60000], [maker, splitMaker, 40000]]) {
      const view = await api(`/orders/${id}`, party);
      assert.equal(view.status, "FILLED", party.label);
      assert.equal(view.fills[0].lots, quantity);
      assert.equal(view.fills[0].tradeId, plannedTrade4);
      assert(!JSON.stringify(view).includes(case4));
    }
    for (const [party, id] of [[single, alternative], [outsider, unapproved]]) {
      assert.equal((await api(`/orders/${id}`, party)).status, "PENDING");
    }
    await api(`/orders/${case4}`, institution, undefined, 404);
    await api(`/orders/${case4}`, null, undefined, 401);

    const initialPeer = await register(institution, [primary], "BUY", 40, 90000, "WETH");
    const filtered = await register(outsider, [primary], "BUY", 100, 120000, "WETH");
    const pending = await register(primary, [institution, maker], "SELL", 100, 80000, "WETH");
    const pendingBefore = await api(`/orders/${pending}`, primary);
    assert.equal(pendingBefore.status, "PENDING");
    assert.equal(pendingBefore.remaining, 100);
    assert.deepEqual(pendingBefore.fills, []);
    await loadRedactedOrder(pending);
    await expect(panel.getByText("Pending", { exact: true })).toBeVisible();
    await panel.getByRole("button", { name: "Preview settlement" }).click();
    await expect(panel.getByText("No eligible match meets the signed terms.")).toBeVisible();
    await panel.scrollIntoViewIfNeeded();
    const pendingAssistant = panel.getByRole("complementary", { name: "Private order assistant", exact: true });
    let pendingChat;
    const pendingTimestamps = await capture("case5", async (video) => {
      await sleep(550);
      const completed = page.waitForResponse((response) =>
        response.url().endsWith("/institution-api/agent/chat/stream") && response.request().method() === "POST");
      await pendingAssistant.getByRole("textbox", { name: "Ask about your order", exact: true }).fill("Why is my order pending?");
      await pendingAssistant.getByRole("button", { name: "Send", exact: true }).click();
      const asked = video.time();
      const response = await completed;
      assert.equal(response.status(), 200);
      assert.match(response.headers()["content-type"], /^application\/x-ndjson/);
      await expect(pendingAssistant.getByText("PENDING", { exact: true }).first()).toBeVisible();
      const proof = await fetch(institutionBase + "/agent/chat/stream", {
        method: "POST",
        headers: { Authorization: "Bearer " + primary.token, "Content-Type": "application/json" },
        body: JSON.stringify({ context: "institution", orderId: pending, current: {}, text: "Why is my order pending?" }),
      });
      assert.equal(proof.status, 200);
      const events = (await proof.text()).trim().split("\n").map(JSON.parse);
      assert.equal(events.at(-1).type, "completed");
      assert.equal(events.at(-1).reply.facts["Order status"], "PENDING");
      const tool = events.find(({ type }) => type === "tool_completed");
      assert.equal(tool?.tool, "get_private_order_status");
      pendingChat = { request: "Why is my order pending?", tool: tool.tool, state: tool.state };
      await panel.scrollIntoViewIfNeeded();
      return { asked, answerVisible: video.time() };
    });
    await pendingAssistant.getByRole("button", { name: "New chat", exact: true }).click();
    await panel.scrollIntoViewIfNeeded();
    let newPeer;
    const timestamps = await capture("case6", async (video) => {
      await expect(panel.getByText("Pending", { exact: true })).toBeVisible();
      await sleep(1500);
      newPeer = await register(maker, [primary], "BUY", 60, 91000, "WETH");
      const authorizedArrival = video.time();
      await expect(panel.getByText("Filled", { exact: true })).toBeVisible();
      await expect(panel.getByRole("heading", { name: "Fill receipt" })).toBeVisible();
      await panel.scrollIntoViewIfNeeded();
      return { authorizedArrival, filledVisible: video.time() };
    });
    const pendingAfter = await api(`/orders/${pending}`, primary);
    const selectedPeers = await Promise.all([api(`/orders/${initialPeer}`, institution), api(`/orders/${newPeer}`, maker)]);
    assert.equal(pendingAfter.status, "FILLED");
    assert.equal(pendingAfter.remaining, 0);
    assert.equal(pendingAfter.fills.length, 1);
    assert.equal((await api(`/orders/${filtered}`, outsider)).status, "PENDING");
    assert(selectedPeers.every((view) => view.fills[0].tradeId === pendingAfter.fills[0].tradeId));

    const audit = JSON.parse(execFileSync(python, ["-m", "scripts.demo.hackathon.institution"], {
      cwd: root,
      input: JSON.stringify({ configPath, keyPath, ledgerPath, case4, pending, orderIds: [case4, splitInstitution, splitMaker, alternative, unapproved] }),
      encoding: "utf8",
    }));
    assert.equal(audit.valid, true);
    assert.equal(externalRequests.length, 0);
    assert(!operations.some(({ kind }) => /rfq|\/settle$|commitment/i.test(kind)));
    const proof = {
      health: { execution: health[0].network, privateLedger: health[1].settlement },
      localOrder,
      signedRequests: { bodyFields: ["ciphertext"], count: operations.filter(({ method, kind }) => method === "POST" && kind === "/orders/encrypted").length },
      unauthorizedRead: "404", unauthenticatedRead: "401", externalRequests: 0, manualSettlements: 0,
      case4: { status: outcome4.status, asset: "WHSK", route: [{ participant: institution.label, lots: 60000 }, { participant: maker.label, lots: 40000 }], ...receiptMetrics(outcome4.fills[0]), alternativeNetMicroUSDT: audit.alternativeNetMicroUSDT, gainVsSingleMicroUSDT: outcome4.fills[0].cashDelta - audit.alternativeNetMicroUSDT, timestamps: immediateTimestamps },
      case5: { status: pendingBefore.status, remainingLots: pendingBefore.remaining, eligibleLots: 40, reason: "Allocated orders require an all-or-none authorized fill; 40 of 100 lots available", orderFingerprint: sha(pending).slice(0, 10), copilot: pendingChat, timestamps: pendingTimestamps },
      case6: { status: pendingAfter.status, asset: "WETH", remainingLots: pendingAfter.remaining, addedLots: 60, ...receiptMetrics(pendingAfter.fills[0]), orderFingerprint: sha(pending).slice(0, 10), reconciled: audit.valid, timestamps },
    };
    await fs.writeFile(resolve(output, "evidence.json"), JSON.stringify(proof, null, 2) + "\n", { mode: 0o600 });
    process.stdout.write(JSON.stringify(proof, null, 2) + "\n");
  } finally {
    if (browser) await browser.close();
    for (const { child } of children) child.kill("SIGTERM");
    await Promise.all(children.map(({ stopped }) => stopped));
    await fs.rm(instance, { force: true, recursive: true });
  }
}

run().catch((error) => {
  console.error(error.message.replace(/0x[a-f\d]{40,}/gi, "[redacted]"));
  process.exitCode = 1;
});
