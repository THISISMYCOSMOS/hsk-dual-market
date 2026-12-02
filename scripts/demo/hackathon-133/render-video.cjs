const { execFile: execute } = require("node:child_process");
const { createRequire } = require("node:module");
const { existsSync } = require("node:fs");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { promisify } = require("node:util");

const execFile = promisify(execute);
const root = path.resolve(__dirname, "../../..");
const { chromium } = createRequire(path.join(root, "frontend/package.json"))("playwright");
const width = 1920;
const height = 1080;
const viewport = { x: 56, y: 179, width: 1200, height: 752 };
const fullViewport = { x: 0, y: 0, width, height: 1000 };

const encode = (value) => String(value).replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[c]);

function room(scene, shot, film) {
  if (film.fullViewport) {
    // cornerLabels: false (v3.1) drops the brand / chain badges; the band then holds only the subtitle.
    const labels = film.cornerLabels === false ? ""
      : `<div class="labels"><span>${encode(film.brand ?? "")}</span><span>${encode(shot.tag ?? scene.tag ?? "")}</span></div>`;
    return `<!doctype html>
<html lang="en"><meta charset="utf-8"><style>
  body { margin: 0; background: #111820; color: #eef5f8; font-family: system-ui, sans-serif; }
  footer { position: absolute; inset: ${fullViewport.height}px 0 0; padding: 7px 36px; background: #101a18; }
  footer.plain { padding: 0 36px; display: flex; align-items: center; justify-content: center; background: #0e1214; }
  .labels { display: flex; justify-content: space-between; color: #9edbce; font-size: 17px; font-weight: 650; }
  .subtitle { margin: 4px 0 0; text-align: center; font-size: 29px; line-height: 1.2; font-weight: 580; }
  footer.plain .subtitle { margin: 0; font-weight: 520; color: #f2f4f5; }
</style><body><footer class="${labels ? "" : "plain"}">
  ${labels}<p class="subtitle">${encode(shot.caption ?? scene.caption ?? "")}</p>
</footer></body></html>`;
  }
  const frame = shot.path
    ? `<div class="screen"></div>`
    : `<div class="hero"><div class="mark">HSK</div><p>${encode(shot.headline ?? scene.title)}</p><span>${encode(shot.subtitle ?? "")}</span></div>`;
  const metrics = (shot.proof ?? scene.proof ?? []).map(([label, value]) =>
    `<div><dt>${encode(label)}</dt><dd>${encode(value)}</dd></div>`).join("");
  const events = (shot.events ?? scene.events ?? []).map((line) => `<li>${encode(line)}</li>`).join("");
  return `<!doctype html>
<html lang="en"><meta charset="utf-8"><style>
  * { box-sizing: border-box }
  body { margin: 0; background: #0e151c; color: #eef5f8; font-family: system-ui, sans-serif; }
  .accent { position: absolute; top: 0; width: 100%; height: 6px; background: #6be4c9; }
  header { position: absolute; left: 56px; right: 56px; top: 31px; }
  .tags { display: flex; align-items: center; justify-content: space-between; color: #9edbce; font-size: 20px; font-weight: 650; }
  .brand { display: flex; align-items: center; gap: 12px; }
  .brand-icon { position: relative; display: inline-block; width: 26px; height: 26px; }
  .brand-icon::before, .brand-icon::after { content: ''; position: absolute; width: 12px; height: 12px; border: 2px solid #8de7d3; border-radius: 3px; }
  .brand-icon::before { top: 1px; right: 1px; }
  .brand-icon::after { bottom: 1px; left: 1px; }
  h1 { font-size: 48px; letter-spacing: -1.2px; font-weight: 680; margin: 11px 0 0; }
  .screen,.hero { position: absolute; left: 55px; top: 178px; width: 1202px; height: 754px; overflow: hidden; background: #111820; border: 1px solid #293a45; }
  .hero { padding: 100px 98px; display: grid; align-content: center; }
  .hero .mark { color: #70e0c5; font-weight: 800; font-size: 42px; }
  .hero p { margin: 24px 0; max-width: 980px; font-size: 73px; line-height: 1.06; letter-spacing: -2px; font-weight: 700; }
  .hero span { font-size: 29px; line-height: 1.35; color: #b5c7d2; }
  aside { position: absolute; left: 1286px; width: 578px; height: 754px; top: 178px; padding: 32px; background: #17232d; border: 1px solid #293a45; overflow: hidden; }
  .proof-title { color: #8de7d3; font-size: 22px; font-weight: 700; margin: 0 0 12px; }
  dl { margin: 0; }
  dl > div { padding: 15px 0; border-bottom: 1px solid #304450; }
  dt { color: #b6c9d4; font-size: 19px; }
  dd { font-size: 28px; line-height: 1.22; font-weight: 680; margin: 4px 0 0; overflow-wrap: anywhere; }
  ul { padding: 0; margin: 24px 0 0; list-style: none; color: #9cded0; font: 19px/1.62 ui-monospace, Menlo, monospace; overflow-wrap: anywhere; }
  li::before { content: '› '; }
  .subtitle { position: absolute; bottom: 30px; left: 56px; right: 56px; padding: 11px 20px; background: #080e15; color: #f3f7f9; text-align: center; font-size: 30px; line-height: 1.22; font-weight: 580; white-space: pre-line; }
  .optimarket { background: #101a18; }
  .optimarket aside { background: #172723; border-color: #2b4840; border-radius: 12px; }
  .optimarket .screen { border-color: #2b4840; border-radius: 12px; }
  .optimarket dl > div { padding: 13px 0; border-color: #2b4840; }
  .optimarket .subtitle { background: #0a1512; border-radius: 8px; }
  .optimarket .tags { letter-spacing: .03em; }
</style><body class="${film.brand ? "optimarket" : ""}"><div class="accent"></div>
<header><div class="tags"><span class="brand">${film.brand ? '<i class="brand-icon" aria-hidden="true"></i>' : ''}${encode(film.brand ?? "HSK DUAL-MARKET")}</span><span>${encode(shot.tag ?? scene.tag ?? "")}</span></div><h1>${encode(scene.title)}</h1></header>
${frame}<aside aria-label="Technical evidence"><p class="proof-title">${encode(shot.proofTitle ?? scene.proofTitle ?? "Execution evidence")}</p><dl>${metrics}</dl>${events ? `<ul>${events}</ul>` : ""}</aside>
<div class="subtitle">${encode(shot.caption ?? scene.caption ?? "")}</div></body></html>`;
}

function srtTime(seconds) {
  const ms = Math.round(seconds * 1000);
  const pad = (v, n = 2) => String(v).padStart(n, "0");
  return `${pad(Math.floor(ms / 3600000))}:${pad(Math.floor(ms / 60000) % 60)}:${pad(Math.floor(ms / 1000) % 60)},${pad(ms % 1000, 3)}`;
}

async function renderSegment(out, background, shot, manifestDir, layout) {
  const args = ["-nostdin", "-v", "error", "-y", "-loop", "1", "-framerate", "30", "-i", background];
  if (shot.path) {
    const source = path.resolve(manifestDir, shot.path);
    const kind = shot.kind ?? (/\.(png|jpe?g)$/i.test(shot.path) ? "image" : "video");
    if (kind === "image") args.push("-loop", "1", "-framerate", "30");
    args.push("-i", source);
    const { x, y, width: w, height: h } = layout;
    // hold: freeze the single source frame at `start` for the shot's duration (a still cut from the capture).
    const trim = (shot.start ? `trim=start=${shot.start},` : "") + (shot.hold ? "trim=end_frame=1," : "");
    const crop = shot.crop ? `crop=${shot.crop.join(":")},` : "";
    const input = trim + "setpts=PTS-STARTPTS," + crop;
    const pad = `scale=${w}:${h}:force_original_aspect_ratio=decrease:force_divisible_by=2:out_color_matrix=bt709:out_range=tv,pad=${w}:${h}:(ow-iw)/2:(oh-ih)/2:${shot.padColor ?? "0x111820"}`;
    args.push("-filter_complex", `[0:v]scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[page];[1:v]${input}${pad},setsar=1,fps=30,tpad=stop_mode=clone:stop_duration=${shot.duration}[screen];[page][screen]overlay=${x}:${y}[out]`, "-map", "[out]");
  }
  args.push("-t", String(shot.duration), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
    "-pix_fmt", "yuv420p", "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
    "-r", "30", "-video_track_timescale", "30000", "-movflags", "+faststart", out);
  await execFile("ffmpeg", args);
}

async function main() {
  const [, , config, outPath = path.join(root, "reports/optimarket-demo-133")] = process.argv;
  if (!config) throw Error("Usage: node scripts/demo/hackathon-133/render-video.cjs MANIFEST.json [OUTPUT_DIRECTORY]");
  const manifest = JSON.parse(await fs.readFile(config, "utf8"));
  const manifestDir = path.dirname(path.resolve(config));
  const duration = manifest.scenes.reduce((sum, scene) => sum + scene.shots.reduce((elapsed, shot) => {
    if (!Number.isFinite(shot.duration) || shot.duration <= 0 || (shot.crop && !shot.crop.every(Number.isInteger)))
      throw Error("Invalid segment dimensions or duration");
    if (manifest.fullViewport && !shot.path)
      throw Error("Full viewport scenes require a recording or screenshot");
    if (shot.path && !existsSync(path.resolve(manifestDir, shot.path)))
      throw Error(`Missing capture ${shot.path}`);
    return elapsed + shot.duration;
  }, 0), 0);
  const expectedSeconds = manifest.expectedSeconds ?? 85;
  if (!Number.isFinite(expectedSeconds) || expectedSeconds <= 0 || Math.abs(duration - expectedSeconds) > 0.01) throw Error(`Unexpected running time ${duration}`);
  const output = path.resolve(outPath);
  await fs.mkdir(output, { recursive: true });
  const scratch = await fs.mkdtemp(path.join(os.tmpdir(), "hsk-video-edit-"));
  const chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
  let browser;
  try {
    browser = await chromium.launch({ executablePath: process.env.CHROME_BIN || (existsSync(chrome) ? chrome : undefined) });
    const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 1 });
    const clips = [];
    const subtitles = [];
    let now = 0;
    for (const scene of manifest.scenes) {
      for (const shot of scene.shots) {
        const index = clips.length + 1;
        const background = path.join(scratch, `text-${index}.png`);
        const out = path.join(scratch, `part-${index}.mp4`);
        await page.setContent(room(scene, shot, manifest));
        if (manifest.brand || manifest.fullViewport) {
          const overflow = await page.evaluate((usesFullViewport) => {
            const caption = document.querySelector(".subtitle");
            let lineHeight = Number.parseFloat(getComputedStyle(caption).lineHeight);
            if (usesFullViewport) {
              // hackathon-133: a long scenario subtitle steps the font down (29px -> min 24px)
              // to stay on one line instead of being rewritten.
              for (let size = 29; size >= 24 && caption.offsetHeight > lineHeight + 1; size--) {
                caption.style.fontSize = size + "px";
                lineHeight = Number.parseFloat(getComputedStyle(caption).lineHeight);
              }
              return caption.offsetHeight > lineHeight + 1;
            }
            const proof = document.querySelector("aside");
            return caption.offsetHeight > (2 * lineHeight + 24) || proof.scrollHeight > proof.clientHeight + 1;
          }, Boolean(manifest.fullViewport));
          if (overflow) throw Error("Evidence or subtitles overflow on " + scene.id + " shot " + index);
        }
        await page.screenshot({ path: background });
        await renderSegment(out, background, shot, manifestDir, manifest.fullViewport ? fullViewport : viewport);
        clips.push(`file part-${index}.mp4`);
        const caption = shot.caption ?? scene.caption ?? "";
        const previous = subtitles.at(-1);
        if (previous && previous.caption === caption) {
          previous.end = now + shot.duration;
        } else {
          subtitles.push({ start: now, end: now + shot.duration, caption });
        }
        now += shot.duration;
      }
    }
    const input = path.join(scratch, "clips.txt");
    await fs.writeFile(input, clips.join("\n") + "\n");
    const filename = manifest.filename ?? "HSK-Dual-Market-Demo.mp4";
    if (!/^[a-zA-Z0-9-]+\.mp4$/.test(filename)) throw Error("Invalid film filename");
    const target = path.join(output, filename);
    await execFile("ffmpeg", ["-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "1", "-i", input,
      "-c", "copy", "-movflags", "+faststart", target]);
    const srt = subtitles.map(({ start, end, caption }, index) =>
      (index + 1) + "\n" + srtTime(start) + " --> " + srtTime(end) + "\n" + caption + "\n"
    ).join("\n");
    await fs.writeFile(path.join(output, "English.srt"), srt);
    const { stdout } = await execFile("ffprobe", ["-v", "error", "-print_format", "json", "-show_entries",
      "stream=codec_name,width,height,r_frame_rate:format=duration,size", target]);
    const encoded = JSON.parse(stdout);
    if (Math.abs(Number(encoded.format.duration) - expectedSeconds) > 0.1) throw Error("Wrong duration after encoding");
    console.log(JSON.stringify(encoded));
  } finally {
    if (browser) await browser.close();
    await fs.rm(scratch, { force: true, recursive: true });
  }
}

main().catch((error) => { console.error(error.message); process.exitCode = 1; });
