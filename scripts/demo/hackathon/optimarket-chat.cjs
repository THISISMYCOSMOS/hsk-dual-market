const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { createRequire } = require("node:module");
const { existsSync } = require("node:fs");
const fs = require("node:fs/promises");
const path = require("node:path");
const { recordViewport } = require("./record.cjs");

const root = path.resolve(__dirname, "../../..");
const { chromium } = createRequire(path.join(root, "frontend/package.json"))("playwright");
const directory = path.resolve(process.argv[2] || path.join(root, ".runtime/optimarket-capture/chat"));
const origin = new URL(process.env.HSK_CAPTURE_URL || "http://127.0.0.1:5199/");
const chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const QUESTIONS = [
  "How is the WHSK pool doing right now?",
  "What happens if I sell 1,000 WHSK?",
  "Draft a sell order for 1,000 WHSK, minimum price 0.08 USDT.",
];

const schema = Object.freeze({
  market: { chainId: 177, source: "HashKey Chain mainnet", mode: "Read-only" },
  execution: { chainId: 31337, source: "HashKey Chain fork", mode: "Local simulation" },
});

function installStreamCapture() {
  const nativeFetch = window.fetch.bind(window);
  window.capturedCopilot = [];
  window.fetch = async (input, options) => {
    const started = performance.now();
    const response = await nativeFetch(input, options);
    const url = new URL(response.url, window.location.origin);
    if (url.origin !== window.location.origin || url.pathname !== "/engine/agent/chat/stream" ||
        !response.ok || !response.body) return response;

    // Read a clone only. The real application still receives the original stream.
    const observer = response.clone().body.getReader();
    const decoder = new TextDecoder();
    void (async () => {
      let pending = "";
      try {
        for (;;) {
          const part = await observer.read();
          pending += decoder.decode(part.value, { stream: !part.done });
          const lines = pending.split("\n");
          pending = lines.pop() || "";
          if (part.done && pending.trim()) lines.push(pending);
          for (const line of lines) {
            if (line.trim()) window.capturedCopilot.push({
              elapsedMs: Math.round(performance.now() - started),
              event: JSON.parse(line),
            });
          }
          if (part.done) return;
        }
      } finally {
        observer.releaseLock();
      }
    })().catch(() => {});
    return response;
  };
}

function installRecordingPointer() {
  const pointer = document.createElement("div");
  const arrow = document.createElement("div");
  Object.assign(pointer.style, {
    position: "fixed", top: "0", left: "0", width: "18px", height: "25px", zIndex: "2147483647",
    pointerEvents: "none", filter: "drop-shadow(0 1px 2px #000)", visibility: "hidden",
  });
  Object.assign(arrow.style, {
    width: "100%", height: "100%", background: "#fff",
    clipPath: "polygon(0 0, 94% 63%, 55% 65%, 78% 92%, 61% 100%, 38% 72%, 16% 95%)",
  });
  pointer.setAttribute("aria-hidden", "true");
  pointer.append(arrow);
  addEventListener("DOMContentLoaded", () => document.body.append(pointer), { once: true });
  addEventListener("pointermove", (event) => {
    pointer.style.transform = `translate(${event.clientX}px, ${event.clientY}px)`;
    pointer.style.visibility = "visible";
  }, { passive: true });
}

function summarize(batch) {
  const done = batch.find(({ event }) => event.type === "completed").event.reply;
  const init = batch.find(({ event }) => event.type === "request_started").event;
  return {
    model: init.model,
    answer: done.explanation ?? done.question,
    modelTools: done.modelTools || [],
    llmCalls: done.llmCalls,
    tokens: done.tokens,
    fallback: done.plannerError,
    latencyMs: done.latencyMs,
    conversationFingerprint: createHash("sha256").update(done.conversationId).digest("hex").slice(0, 16),
    sources: done.sources,
    results: done.results,
    proposals: done.proposals,
    events: batch.map(({ elapsedMs, event }) => ({
      elapsedMs,
      type: event.type,
      ...(["tool_started", "tool_completed"].includes(event.type)
        ? { tool: event.tool, ...(event.selectedBy && { selectedBy: event.selectedBy }), ...(event.state && { state: event.state }) }
        : {}),
    })),
  };
}

async function main() {
  assert(origin.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(origin.hostname),
    "Capture requires a local app.");
  await fs.mkdir(directory, { recursive: true });
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN || (existsSync(chrome) ? chrome : undefined) });
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 900 },
      deviceScaleFactor: 1,
      locale: "en-US",
      timezoneId: "UTC",
    });
    page.setDefaultTimeout(90000);
    await page.addInitScript(installStreamCapture);
    await page.addInitScript(installRecordingPointer);
    let registrationRequests = 0;
    page.on("request", (request) => {
      if (request.method() === "POST" && new URL(request.url()).pathname === "/engine/orders") registrationRequests++;
    });
    await page.goto(origin.href, { waitUntil: "networkidle" });
    const assistant = page.getByRole("complementary", { name: "Order assistant", exact: true });
    const qty = page.getByLabel("WHSK quantity", { exact: true });
    const price = page.getByLabel(/Minimum sale price/);
    const delay = (ms) => page.waitForTimeout(ms);
    let pointer = { x: 720, y: 450 };
    const glideTo = async (target, { steps = 14, stepDelay = 32 } = {}) => {
      await target.scrollIntoViewIfNeeded();
      const bounds = await target.boundingBox();
      assert(bounds && bounds.width && bounds.height, "Pointer target hidden");
      const destination = { x: bounds.x + bounds.width / 2, y: bounds.y + bounds.height / 2 };
      const start = pointer;
      for (let step = 1; step <= steps; step++) {
        const progress = step / steps;
        const eased = progress * progress * (3 - 2 * progress);
        pointer = {
          x: start.x + (destination.x - start.x) * eased,
          y: start.y + (destination.y - start.y) * eased,
        };
        await page.mouse.move(pointer.x, pointer.y);
        await delay(stepDelay);
      }
    };
    const clickPointer = () => page.mouse.click(pointer.x, pointer.y);
    const still = (file) => page.screenshot({ path: path.join(directory, file + ".png") });
    const summary = () => assistant.getByRole("textbox", { name: /Ask about your order/ });
    await assistant.waitFor();
    await page.getByRole("button", { name: "Order", exact: true }).waitFor();
    await still("retail-home");
    await qty.fill("750");
    await price.fill("0.079");
    assert.equal(await qty.inputValue(), "750");
    assert.equal(await price.inputValue(), "0.079");
    const before = { quantity: "750", minimumPrice: "0.079" };
    const evidence = { environments: schema, viewport: { width: 1440, height: 900 } };
    const panel = async (action) => {
      await assistant.getByLabel("Chat options").click();
      await assistant.getByRole("button", { name: action, exact: true }).click();
    };
    const scroll = (locator, offset = 8) => locator.evaluate((node, offset) => {
      const thread = node.closest(".assistant-thread");
      thread.scrollBy({ top: node.getBoundingClientRect().top - thread.getBoundingClientRect().top - offset });
    }, offset);
    const shots = async (key, marker, target) => {
      if (target) await scroll(target);
      await delay(250);
      await still(key + "-" + marker);
      return { file: key + "-" + marker + ".png" };
    };
    const turn = async (key, question, shoot) => {
      const marks = {};
      const frames = {};
      const composer = summary();
      assert.equal(await composer.inputValue(), "", "Start every question with an empty composer.");
      await glideTo(composer, { steps: 10, stepDelay: 22 });
      await clickPointer();
      const recorder = await recordViewport(page, path.join(directory, key + ".mp4"));
      const mark = (name) => { marks[name] = Number(recorder.time().toFixed(3)); };
      const shown = async (name, target) => {
        if (target) await scroll(target);
        await delay(200);
        mark(name);
        frames[name] = await shots(key, name);
      };
      try {
        const offset = await page.evaluate(() => window.capturedCopilot.length);
        mark("promptStart");
        await delay(240);
        mark("typing");
        await composer.pressSequentially(question, { delay: key === "draft" ? 52 : 61 });
        mark("question");
        await still(key + "-question");
        frames.question = { file: key + "-question.png" };
        await delay(195);
        await glideTo(assistant.getByRole("button", { name: "Send", exact: true }), { steps: 10, stepDelay: 22 });
        mark("send");
        await clickPointer();
        mark("sent");
        await page.waitForFunction((offset) =>
          window.capturedCopilot.slice(offset).some(({ event }) => event.type === "completed" || event.type === "error"), offset);
        const batch = await page.evaluate((offset) => window.capturedCopilot.slice(offset), offset);
        assert(batch.some(({ event }) => event.type === "completed"),
          "The real Copilot stream did not complete.");
        const report = summarize(batch);
        assert(report.answer && !/[가-힣]/.test(report.answer), "Film replies must be in English.");
        const resultReview = assistant.locator(".assistant-exchange").last();
        await resultReview.locator(".assistant-answer").waitFor();
        await assistant.getByRole("button", { name: "Send", exact: true }).waitFor();
        mark("response");
        for (const [type, label] of [["tool_started", "tool"], ["structured_result", "results"], ["text_delta", "firstText"]]) {
          const event = report.events.find((event) => event.type === type);
          if (event) marks[label] = Number((marks.send + event.elapsedMs / 1000).toFixed(3));
        }
        await shoot({ report, shown, mark, resultReview });
        mark("end");
        evidence[key] = { video: key + ".mp4", question, markers: marks, frames, ...report };
        await fs.writeFile(path.join(directory, "chat-evidence.json"), JSON.stringify(evidence, null, 2) + "\n");
        console.log(key, JSON.stringify({ markers: marks, modelTools: report.modelTools,
          blocks: report.sources?.map((source) => source.block), fallback: report.fallback }));
      } finally {
        await recorder.finish();
      }
    };

    await panel("Expand chat");
    const overlay = page.getByRole("dialog", { name: "Order assistant" });
    await overlay.waitFor();
    // Make the native expanded transcript legible at video scale. It still renders the live API result.
    await page.addStyleTag({ content: `
      .assistant-expanded > .order-assistant { height: 100%; min-height: 0; font-size: 16px; }
      .assistant-expanded .assistant-thread { flex: 1 1 0; min-height: 0; }
      .assistant-expanded .assistant-facts { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 7px 15px; }
      .assistant-expanded .assistant-facts > div { display: grid; gap: 3px; border: 0; }
      .assistant-expanded .assistant-result + .assistant-result { margin-top: 14px; }
      .assistant-expanded .assistant-result h3 { font-size: 1.05rem; margin-bottom: 6px; }
      .assistant-expanded .assistant-answer a { color: #a4e9dc; }
      .assistant-expanded .assistant-compose textarea { font-size: 21px; }
      .assistant-expanded .assistant-question { font-size: 18px; }
      .capture-answer .assistant-expanded .assistant-exchange:has(~ .assistant-exchange),
      .capture-answer .assistant-expanded .assistant-result { display: none; }
      .capture-answer .assistant-expanded .assistant-answer p { font-size: 22px; line-height: 1.45; }
    ` });
    const simplifyAnswer = (enabled) => page.evaluate((enabled) =>
      document.documentElement.classList.toggle("capture-answer", enabled), enabled);
    await simplifyAnswer(true);
    const captureAnswer = (shown, resultReview) => shown("answer", resultReview.locator(".assistant-question"));
    await turn("overview", QUESTIONS[0], async ({ report, shown, resultReview }) => {
      for (const tool of ["get_pool_state", "get_pool_activity"]) {
        assert(report.results?.some((item) => item.tool === tool && item.state === "AVAILABLE"),
          "Overview data unavailable for " + tool);
      }
      assert(report.modelTools.includes("get_pool_state"), "The overview requires an actual model-selected pool tool.");
      assert(report.sources.some((source) => source.chainId === 177 && source.block), "Mainnet block missing.");
      assert.match(report.answer, /1 WHSK is worth about/);
      assert.match(report.answer, /buys.*sells/);
      assert.doesNotMatch(report.answer, /You would get about/);
      await captureAnswer(shown, resultReview);
      await simplifyAnswer(false);
      await shown("pool", resultReview.getByText("Pool overview", { exact: true }));
      await shown("activity", resultReview.getByText("Recent swaps", { exact: true }));
      const source = resultReview.getByText("Sources", { exact: true });
      await source.click();
      await shown("sources", source);
      await source.click();
      await simplifyAnswer(true);
    });
    await turn("quote", QUESTIONS[1], async ({ report, shown, resultReview }) => {
      const quote = report.results.find((item) => item.tool === "get_price_impact");
      assert(quote?.state === "AVAILABLE" && report.sources.some((source) => source.chainId === 177),
        "Quoter did not produce a real mainnet quote.");
      assert(report.modelTools.includes("get_price_impact"), "The quote requires an actual model-selected price impact tool.");
      assert.match(report.answer, /You would get about/);
      assert.match(report.answer, /Network fees are separate/);
      await captureAnswer(shown, resultReview);
      await simplifyAnswer(false);
      await shown("quote", resultReview.locator(".assistant-question"));
      const source = resultReview.getByText("Sources", { exact: true });
      await source.click();
      await shown("sources", source);
      await source.click();
      await simplifyAnswer(true);
    });
    await turn("draft", QUESTIONS[2], async ({ report, shown, mark, resultReview }) => {
      assert.deepEqual(report.proposals, { side: "SELL", amount: "1000", price: "0.08" });
      await captureAnswer(shown, resultReview);
      await panel("Restore panel");
      await overlay.waitFor({ state: "hidden" });
      const draft = assistant.locator(".assistant-draft");
      const useProposal = (name) => draft.getByRole("group", { name, exact: true })
        .getByRole("radio", { name: "Use proposal", exact: true });
      const quantityChoice = useProposal("Quantity");
      const priceChoice = useProposal("Limit price");
      const confirm = assistant.getByRole("button", { name: "Confirm selected changes", exact: true });
      await shown("review", draft);
      await delay(730);
      assert.equal(await quantityChoice.isChecked(), false);
      assert.equal(await priceChoice.isChecked(), false);
      assert(await confirm.isDisabled(), "Draft needs both choices before confirming.");
      mark("chooseStart");
      await glideTo(quantityChoice.locator(".."));
      await delay(300);
      await clickPointer();
      assert(await quantityChoice.isChecked(), "The quantity radio should reflect the click.");
      mark("chooseQuantity");
      await delay(660);
      await glideTo(priceChoice.locator(".."));
      await delay(320);
      await clickPointer();
      assert(await priceChoice.isChecked(), "The price radio should reflect the click.");
      mark("choosePrice");
      await shown("readyToApply");
      await delay(370);
      await glideTo(confirm);
      await delay(340);
      mark("confirmClick");
      await clickPointer();
      await assistant.getByText("Changes applied to the order form. Review the order before signing.").waitFor();
      assert.equal(await qty.inputValue(), "1,000");
      assert.equal(await price.inputValue(), "0.08");
      assert.equal(registrationRequests, 0, "The draft must not make an order registration.");
      await shown("applied");
      mark("verified");
      await delay(4200);
    });
    evidence.orderForm = { before, after: { quantity: await qty.inputValue(), minimumPrice: await price.inputValue() },
      orderRegistrationRequests: registrationRequests };
    assert.equal(evidence.overview.conversationFingerprint, evidence.quote.conversationFingerprint);
    assert.equal(evidence.quote.conversationFingerprint, evidence.draft.conversationFingerprint);
    await fs.writeFile(path.join(directory, "chat-evidence.json"), JSON.stringify(evidence, null, 2) + "\n");
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error.stack || error); process.exitCode = 1; });
