const fs = require("node:fs/promises");
const path = require("node:path");
const { execFile: execute } = require("node:child_process");
const { promisify } = require("node:util");

const execFile = promisify(execute);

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

module.exports = { recordViewport };
