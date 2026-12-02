// Records the local-app scenes (0:00-0:44) of the 133 demo in one continuous take:
// retail home, Copilot pool question, Copilot draft + confirm, and a quote where no route beats the DEX.
// Adapted from scripts/demo/hackathon/optimarket-chat.cjs (stream capture, cursor, typed prompts).
// Usage: node scripts/demo/hackathon-133/capture-local.cjs OUT_DIR   (HSK_CAPTURE_URL defaults to http://127.0.0.1:5188/)
const assert = require("node:assert/strict");
const { createRequire } = require("node:module");
const fs = require("node:fs/promises");
const path = require("node:path");
const { recordViewport, installRecordingPointer, glider } = require("./record.cjs");

const root = path.resolve(__dirname, "../../..");
const { chromium } = createRequire(path.join(root, "frontend/package.json"))("playwright");
const out = path.resolve(process.argv[2] || path.join(root, ".runtime/optimarket-133/local"));
const origin = new URL(process.env.HSK_CAPTURE_URL || "http://127.0.0.1:5188/");
const VIEWPORT = { width: 1280, height: 667 };
const SCALE = 1.5;
const POOL_QUESTION = "How is the WHSK pool doing right now?";
const DRAFT_QUESTION = "Draft a sell order for 1,000 WHSK, minimum price 0.08 USDT.";
const NO_ROUTE_QUANTITY = "10";

function installStreamCapture() {
  const nativeFetch = window.fetch.bind(window);
  window.capturedCopilot = [];
  window.fetch = async (input, options) => {
    const started = performance.now();
    const response = await nativeFetch(input, options);
    const url = new URL(response.url, window.location.origin);
    if (url.origin !== window.location.origin || url.pathname !== "/engine/agent/chat/stream" || !response.ok || !response.body)
      return response;
    // Read a clone only. The application still receives the original stream.
    const observer = response.clone().body.getReader();
    const decoder = new TextDecoder();
    void (async () => {
      let pending = "";
      for (;;) {
        const part = await observer.read();
        pending += decoder.decode(part.value, { stream: !part.done });
        const lines = pending.split("\n");
        pending = lines.pop() || "";
        if (part.done && pending.trim()) lines.push(pending);
        for (const line of lines) if (line.trim())
          window.capturedCopilot.push({ elapsedMs: Math.round(performance.now() - started), event: JSON.parse(line) });
        if (part.done) return;
      }
    })().catch(() => {});
    return response;
  };
}

function summarize(batch) {
  const done = batch.find(({ event }) => event.type === "completed")?.event.reply ?? {};
  const init = batch.find(({ event }) => event.type === "request_started")?.event ?? {};
  return {
    model: init.model ?? null,
    answer: done.explanation ?? done.question ?? null,
    modelTools: done.modelTools || [],
    plannerError: done.plannerError ?? null,
    llmCalls: done.llmCalls ?? null,
    tokens: done.tokens ?? null,
    latencyMs: done.latencyMs ?? null,
    sources: done.sources ?? [],
    proposals: done.proposals ?? null,
    events: batch.map(({ elapsedMs, event }) => ({ elapsedMs, type: event.type,
      ...(event.tool ? { tool: event.tool } : {}), ...(event.selectedBy ? { selectedBy: event.selectedBy } : {}) })),
  };
}

async function main() {
  assert(origin.protocol === "http:" && ["localhost", "127.0.0.1"].includes(origin.hostname), "Local app only.");
  await fs.mkdir(out, { recursive: true });
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN });
  const evidence = { url: origin.href, viewport: VIEWPORT, deviceScaleFactor: SCALE, markers: {}, stills: {} };
  try {
    const context = await browser.newContext({ viewport: VIEWPORT, deviceScaleFactor: SCALE, locale: "en-US", timezoneId: "UTC" });
    await context.addInitScript(installStreamCapture);
    await context.addInitScript(installRecordingPointer);
    const page = await context.newPage();
    page.setDefaultTimeout(240000);
    const posts = [];
    page.on("request", (request) => {
      if (request.method() === "POST") posts.push(new URL(request.url()).pathname);
    });
    await page.goto(origin.href, { waitUntil: "networkidle" });
    const status = await page.evaluate(() => fetch("/engine/agent/status").then((r) => r.json()));
    evidence.engineStatus = { mode: status.mode, network: status.network, chainId: status.chainId, broadcastEnabled: status.broadcastEnabled };
    await page.getByRole("button", { name: "Market", exact: true }).click();
    const entry = page.getByRole("region", { name: "Order entry" });
    const assistant = page.getByRole("complementary", { name: "Order assistant", exact: true });
    const composer = assistant.getByRole("textbox", { name: /Ask about your order/ });
    const send = assistant.getByRole("button", { name: "Send", exact: true });
    const qty = page.getByLabel("WHSK quantity", { exact: true });
    const price = page.getByLabel(/Minimum sale price/);
    const result = page.getByRole("region", { name: "Trade result" });
    await assistant.waitFor();
    evidence.visibleEngineLabel = (await page.locator("body").innerText()).match(/Local order book|Local engine[^\n]*|HSK fork[^\n]*/g);
    evidence.formBefore = { quantity: await qty.inputValue(), minimumPrice: await price.inputValue() };
    const pointer = glider(page, { x: 640, y: 330 });
    await page.mouse.move(640, 330);

    const recorder = await recordViewport(page, path.join(out, "local.mp4"), { scale: SCALE });
    const mark = (name) => { evidence.markers[name] = Number(recorder.time().toFixed(3)); };
    const still = async (name) => {
      await page.screenshot({ path: path.join(out, name + ".png") });
      evidence.stills[name] = name + ".png";
    };
    const scrollThread = (locator, offset = 6) => locator.evaluate((node, offset) => {
      const thread = node.closest(".assistant-thread") || node.closest("[class*=thread]");
      if (thread) thread.scrollBy({ top: node.getBoundingClientRect().top - thread.getBoundingClientRect().top - offset });
      else node.scrollIntoView({ block: "start" });
    }, offset);
    const ask = async (key, question) => {
      const offset = await page.evaluate(() => window.capturedCopilot.length);
      await pointer.glideTo(composer, { steps: 12, stepDelay: 26 });
      await pointer.click();
      mark(key + "PromptStart");
      await page.waitForTimeout(250);
      await composer.pressSequentially(question, { delay: 45 });
      mark(key + "Typed");
      await page.waitForTimeout(250);
      await pointer.glideTo(send, { steps: 10, stepDelay: 24 });
      await page.waitForTimeout(120);
      mark(key + "Send");
      await pointer.click();
      mark(key + "Sent");
      await page.waitForFunction((offset) => window.capturedCopilot.slice(offset)
        .some(({ event }) => event.type === "completed" || event.type === "error"), offset);
      const batch = await page.evaluate((offset) => window.capturedCopilot.slice(offset), offset);
      assert(batch.some(({ event }) => event.type === "completed"), "Copilot stream did not complete");
      await send.waitFor();
      await page.waitForTimeout(400);
      mark(key + "Response");
      return summarize(batch);
    };
    try {
      // 0:00 retail home, still.
      mark("home");
      await page.waitForTimeout(800);
      await still("home");
      await page.waitForTimeout(2600);

      // 0:05 pool question.
      evidence.pool = { question: POOL_QUESTION, ...(await ask("pool", POOL_QUESTION)) };
      const poolExchange = assistant.locator(".assistant-exchange").last();
      await scrollThread(poolExchange.locator(".assistant-question"));
      await page.waitForTimeout(300);
      mark("poolAnswer");
      await still("pool-answer");
      await page.waitForTimeout(2600);
      const sources = poolExchange.getByText("Sources", { exact: true });
      await pointer.glideTo(sources, { steps: 12, stepDelay: 26 });
      await pointer.click();
      await page.waitForTimeout(250);
      await scrollThread(sources, 4);
      await page.waitForTimeout(300);
      mark("poolSources");
      await still("pool-sources");
      evidence.pool.sourcesText = (await poolExchange.locator(".assistant-sources").innerText()).replace(/\s+/g, " ");
      await page.waitForTimeout(4200);

      // 0:18 draft request, final conditions, confirm.
      evidence.draft = { question: DRAFT_QUESTION, ...(await ask("draft", DRAFT_QUESTION)) };
      const draft = assistant.locator(".assistant-draft").last();
      await draft.waitFor();
      await scrollThread(assistant.locator(".assistant-exchange").last().locator(".assistant-question"));
      await page.waitForTimeout(300);
      mark("draftCard");
      await still("draft-card");
      await page.waitForTimeout(2200);
      const conditions = assistant.getByText("Final order form conditions", { exact: true }).last();
      await pointer.glideTo(conditions, { steps: 12, stepDelay: 28 });
      await page.waitForTimeout(200);
      mark("conditionsClick");
      await pointer.click();
      await page.waitForTimeout(300);
      await scrollThread(conditions, 4);
      await page.waitForTimeout(300);
      mark("conditionsOpen");
      await still("draft-conditions");
      evidence.draft.finalConditions = (await conditions.locator("xpath=..").innerText()).replace(/\s+/g, " ");
      await page.waitForTimeout(2600);
      const confirm = assistant.getByRole("button", { name: "Confirm selected changes", exact: true });
      const registrationsBefore = posts.filter((p) => p === "/engine/orders").length;
      await pointer.glideTo(confirm, { steps: 12, stepDelay: 28 });
      await page.waitForTimeout(250);
      mark("confirmClick");
      await pointer.click();
      await assistant.getByText(/Changes applied to the order form/).last().waitFor();
      await page.waitForTimeout(300);
      mark("applied");
      evidence.formAfterDraft = { quantity: await qty.inputValue(), minimumPrice: await price.inputValue() };
      assert.equal(evidence.formAfterDraft.minimumPrice, "0.08");
      assert.equal(evidence.formAfterDraft.quantity.replaceAll(",", ""), "1000");
      evidence.orderRegistrationRequestsDuringDraft = posts.filter((p) => p === "/engine/orders").length - registrationsBefore;
      assert.equal(evidence.orderRegistrationRequestsDuringDraft, 0, "The draft must not register an order");
      await pointer.glideTo(price, { steps: 14, stepDelay: 28 });
      mark("formShown");
      await still("draft-applied");
      await page.waitForTimeout(3200);

      // 0:36 quote with no better route.
      await pointer.glideTo(qty, { steps: 12, stepDelay: 24 });
      await pointer.click();
      mark("qtyEdit");
      await qty.press("Control+A");
      await qty.pressSequentially(NO_ROUTE_QUANTITY, { delay: 160 });
      await page.waitForTimeout(250);
      const quote = page.getByRole("button", { name: /Get quote/ });
      await pointer.glideTo(quote, { steps: 10, stepDelay: 24 });
      mark("quoteClick");
      const [response] = await Promise.all([
        page.waitForResponse((r) => r.url().endsWith("/engine/retail/preview") && r.request().method() === "POST"),
        pointer.click(),
      ]);
      const body = await response.json();
      evidence.noRoute = { request: JSON.parse(response.request().postData()), status: body.status, total: body.total,
        execution: body.details?.execution, referenceOnly: body.details?.referenceOnly, counterorderWHSK: body.details?.counterorderWHSK,
        routeCosts: body.routeCosts, referenceLegs: body.referenceLegs };
      await page.waitForTimeout(700);
      mark("noRouteResult");
      evidence.noRoute.tradeResultText = (await result.innerText()).replace(/\s+/g, " ");
      evidence.noRoute.pageMentionsNoBetterRoute = /No Better Route/i.test(await page.locator("body").innerText());
      await still("no-route");
      await page.waitForTimeout(4500);
      mark("end");
    } finally {
      await recorder.finish();
    }
    evidence.posts = posts;
    await fs.writeFile(path.join(out, "local-evidence.json"), JSON.stringify(evidence, null, 2) + "\n");
    console.log(JSON.stringify({ markers: evidence.markers, pool: { modelTools: evidence.pool.modelTools, plannerError: evidence.pool.plannerError, sources: evidence.pool.sources },
      draft: { modelTools: evidence.draft.modelTools, plannerError: evidence.draft.plannerError, proposals: evidence.draft.proposals, llmCalls: evidence.draft.llmCalls },
      noRoute: { status: evidence.noRoute.status, total: evidence.noRoute.total, noBetterRouteText: evidence.noRoute.pageMentionsNoBetterRoute } }, null, 1));
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error.stack || error); process.exitCode = 1; });
