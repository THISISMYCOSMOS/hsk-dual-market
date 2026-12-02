const fs = require("node:fs/promises");
const path = require("node:path");
const { execFile: execute } = require("node:child_process");
const { promisify } = require("node:util");

const execFile = promisify(execute);

// Localize the live status copy used in the English recording. The actual
// order state, timing, fields and facts still come from the application.
function installEnglishOrderStatus() {
  const explanations = new Map([
    ["일부가 체결됐고 잔량은 조건에 맞는 상대 주문을 기다리고 있습니다.", "Part of the order filled. The rest is waiting for a compatible order."],
    ["조건에 맞는 상대 주문을 찾지 못했습니다.", "No matching order meets your terms yet."],
    ["서명한 수수료 한도로는 운영 비용을 충당할 수 없습니다.", "The signed fee limit does not cover the execution cost."],
    ["기록된 견적이 서명한 최소 절감 조건을 충족하지 못했습니다.", "The quote did not meet your minimum savings."],
    ["실행 비용을 확인할 수 없어 경로가 선택되지 않았습니다.", "Execution costs could not be verified, so no route was selected."],
    ["기록된 지갑 잔액이 필요한 금액보다 적습니다.", "The recorded wallet balance is too low for this order."],
    ["정산 계약에 승인된 한도가 부족합니다.", "The approved settlement allowance is too low."],
    ["체결 시뮬레이션에서 실행 가능성을 확인하지 못했습니다.", "The simulation could not confirm that the order could settle."],
    ["조건에 맞는 경로가 있지만 사용자의 확인 또는 승인이 필요합니다.", "A matching route is available and needs your approval."],
    ["기록에 승인된 체결 경로가 없습니다.", "There is no approved execution route for this order yet."],
    ["주문이 체결됐습니다.", "The order filled."],
    ["주문 기한이 지나 잔량이 만료됐습니다.", "The order expired with some quantity unfilled."],
    ["주문이 취소됐습니다.", "The order was canceled."],
    ["정산 계약에서 주문 취소가 확인됐습니다.", "The settlement contract confirmed the cancellation."],
    ["주문의 정산이 실패했습니다. 체결 결과를 확인해 주세요.", "Settlement failed. Check the order result."],
    ["취소가 접수됐으며 결과 확인을 기다리고 있습니다.", "Cancellation was requested and is awaiting confirmation."],
    ["취소가 실패했습니다. 주문 상태를 다시 확인해 주세요.", "Cancellation failed. Check the current order status."],
    ["전송 결과 확인을 기다리고 있습니다.", "The order was submitted and is awaiting confirmation."],
    ["체결 계획이 예약되었습니다. 정산 상태를 확인해 주세요.", "A fill plan is reserved. Check the settlement status."],
    ["정산 영수증 확인을 기다리고 있습니다.", "Waiting for the settlement receipt."],
    ["주문 기록에서 확인할 수 있는 상태 정보가 부족합니다.", "There is not enough information to confirm the order status."],
    ["이 실행에서 해당 주문 기록을 찾을 수 없습니다.", "This order was not found in the current session."],
  ]);
  const outcomes = [
    [" 주문은 대기 중입니다.", " The order is still pending."],
    [" 즉시 주문은 미체결로 종료됐습니다.", " The immediate order closed without a fill."],
  ];
  const update = () => {
    const selector = '[aria-label="Live order status"] :is([lang="ko"], [data-recorded-language="en"])';
    for (const node of document.querySelectorAll(selector)) {
      const source = node.textContent.trim();
      if (!/[가-힣]/.test(source)) continue;
      const outcome = outcomes.find(([suffix]) => source.endsWith(suffix));
      const explanation = explanations.get(outcome ? source.slice(0, -outcome[0].length) : source);
      node.hidden = !explanation;
      if (!explanation) continue;
      const text = explanation + (outcome?.[1] ?? "");
      if (node.firstChild?.nodeType === Node.TEXT_NODE) node.firstChild.nodeValue = text;
      else node.textContent = text;
      node.lang = "en";
      node.dataset.recordedLanguage = "en";
    }
  };
  const observer = new MutationObserver(update);
  observer.observe(document, { childList: true, characterData: true, subtree: true });
  update();
}

/** Record Chromium's visible viewport through CDP using the installed ffmpeg. */
async function recordViewport(page, filename) {
  const staging = await fs.mkdtemp(path.join(path.dirname(filename), ".frames-"));
  const client = await page.context().newCDPSession(page);
  const frames = [];
  let started;
  const writeTasks = [];
  const viewport = page.viewportSize();
  const width = Math.floor((viewport?.width ?? 1440) / 2) * 2;
  const height = Math.floor((viewport?.height ?? 900) / 2) * 2;
  function addFrame(data, seconds) {
    const name = `frame-${String(frames.length).padStart(5, "0")}.jpg`;
    frames.push({ name, seconds });
    writeTasks.push(fs.writeFile(path.join(staging, name), Buffer.from(data, "base64")));
  }
  try {
    const initial = await client.send("Page.captureScreenshot", { format: "jpeg", quality: 86 });
    started = performance.now();
    addFrame(initial.data, 0);
    client.on("Page.screencastFrame", (event) => {
      addFrame(event.data, (performance.now() - started) / 1000);
      void client.send("Page.screencastFrameAck", { sessionId: event.sessionId }).catch(() => {});
    });
    await client.send("Page.startScreencast", {
      format: "jpeg",
      quality: 86,
      maxWidth: width,
      maxHeight: height,
    });
  } catch (error) {
    await client.detach().catch(() => {});
    await Promise.allSettled(writeTasks);
    await fs.rm(staging, { force: true, recursive: true });
    throw error;
  }

  return {
    time: () => (performance.now() - started) / 1000,
    async finish() {
      try {
        await client.send("Page.stopScreencast");
        const end = (performance.now() - started) / 1000;
        await Promise.all(writeTasks);
        const lines = ["ffconcat version 1.0"];
        frames.forEach(({ name, seconds }, index) => {
          const next = frames[index + 1]?.seconds ?? end;
          lines.push(`file ${name}`, `duration ${Math.max(0.001, next - seconds).toFixed(4)}`);
        });
        lines.push(`file ${frames.at(-1).name}`);
        const concatPath = path.join(staging, "frames.ffconcat");
        await fs.writeFile(concatPath, lines.join("\n") + "\n");
        await execFile("ffmpeg", ["-v", "error", "-y", "-f", "concat", "-safe", "1", "-i", concatPath,
          "-vf", `scale=${width}:${height}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=${width}:${height}:(ow-iw)/2:(oh-ih)/2:0x111820,fps=30,format=yuv420p`,
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
          "-movflags", "+faststart", filename]);
      } finally {
        await client.detach().catch(() => {});
        await fs.rm(staging, { force: true, recursive: true });
      }
    },
  };
}

module.exports = { installEnglishOrderStatus, recordViewport };
