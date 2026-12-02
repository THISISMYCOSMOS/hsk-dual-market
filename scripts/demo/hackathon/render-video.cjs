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

const encode = (value) => String(value).replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[c]);

function room(scene, shot) {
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
  .subtitle { position: absolute; bottom: 30px; left: 56px; right: 56px; padding: 11px 20px; background: #080e15; color: #f3f7f9; text-align: center; font-size: 30px; line-height: 1.22; font-weight: 580; }
</style><body><div class="accent"></div>
<header><div class="tags"><span>HSK DUAL-MARKET</span><span>${encode(shot.tag ?? scene.tag ?? "")}</span></div><h1>${encode(scene.title)}</h1></header>
${frame}<aside aria-label="Technical evidence"><p class="proof-title">${encode(shot.proofTitle ?? scene.proofTitle ?? "Execution evidence")}</p><dl>${metrics}</dl>${events ? `<ul>${events}</ul>` : ""}</aside>
<div class="subtitle">${encode(shot.caption ?? scene.caption ?? "")}</div></body></html>`;
}

function srtTime(seconds) {
  const ms = Math.round(seconds * 1000);
  const pad = (v, n = 2) => String(v).padStart(n, "0");
  return `${pad(Math.floor(ms / 3600000))}:${pad(Math.floor(ms / 60000) % 60)}:${pad(Math.floor(ms / 1000) % 60)},${pad(ms % 1000, 3)}`;
}

async function renderSegment(out, background, shot, manifestDir) {
  const args = ["-nostdin", "-v", "error", "-y", "-loop", "1", "-framerate", "30", "-i", background];
  if (shot.path) {
    const source = path.resolve(manifestDir, shot.path);
    const kind = shot.kind ?? (/\.(png|jpe?g)$/i.test(shot.path) ? "image" : "video");
    if (kind === "image") args.push("-loop", "1", "-framerate", "30");
    if (shot.start) args.push("-ss", String(shot.start));
    args.push("-i", source);
    const { x, y, width: w, height: h } = viewport;
    const crop = shot.crop ? `crop=${shot.crop.join(":")},` : "";
    const pad = `scale=${w}:${h}:force_original_aspect_ratio=decrease:force_divisible_by=2:out_color_matrix=bt709:out_range=tv,pad=${w}:${h}:(ow-iw)/2:(oh-ih)/2:0x111820`;
    args.push("-filter_complex", `[0:v]scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[page];[1:v]${crop}${pad},setsar=1,fps=30,tpad=stop_mode=clone:stop_duration=${shot.duration}[screen];[page][screen]overlay=${x}:${y}[out]`, "-map", "[out]");
  }
  args.push("-t", String(shot.duration), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
    "-pix_fmt", "yuv420p", "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
    "-r", "30", "-video_track_timescale", "30000", "-movflags", "+faststart", out);
  await execFile("ffmpeg", args);
}

async function main() {
  const [, , config, outPath = path.join(root, "reports/hackathon-demo")] = process.argv;
  if (!config) throw Error("Usage: node scripts/demo/hackathon/render-video.cjs MANIFEST.json [OUTPUT_DIRECTORY]");
  const manifest = JSON.parse(await fs.readFile(config, "utf8"));
  const manifestDir = path.dirname(path.resolve(config));
  const duration = manifest.scenes.reduce((sum, scene) => sum + scene.shots.reduce((elapsed, shot) => {
    if (!Number.isFinite(shot.duration) || shot.duration <= 0 || (shot.crop && !shot.crop.every(Number.isInteger)))
      throw Error("Invalid segment dimensions or duration");
    if (shot.path && !existsSync(path.resolve(manifestDir, shot.path)))
      throw Error(`Missing capture ${shot.path}`);
    return elapsed + shot.duration;
  }, 0), 0);
  if (Math.abs(duration - 85) > 0.01) throw Error(`Expected 85 seconds, got ${duration}`);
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
        await page.setContent(room(scene, shot));
        await page.screenshot({ path: background });
        await renderSegment(out, background, shot, manifestDir);
        clips.push(`file part-${index}.mp4`);
        subtitles.push(`${index}\n${srtTime(now)} --> ${srtTime(now + shot.duration)}\n${shot.caption ?? scene.caption}\n`);
        now += shot.duration;
      }
    }
    const input = path.join(scratch, "clips.txt");
    await fs.writeFile(input, clips.join("\n") + "\n");
    const target = path.join(output, "HSK-Dual-Market-Demo.mp4");
    await execFile("ffmpeg", ["-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "1", "-i", input,
      "-c", "copy", "-movflags", "+faststart", target]);
    await fs.writeFile(path.join(output, "English.srt"), subtitles.join("\n"));
    const { stdout } = await execFile("ffprobe", ["-v", "error", "-print_format", "json", "-show_entries",
      "stream=codec_name,width,height,r_frame_rate:format=duration,size", target]);
    const encoded = JSON.parse(stdout);
    if (Math.abs(Number(encoded.format.duration) - 85) > 0.1) throw Error("Wrong duration after encoding");
    console.log(JSON.stringify(encoded));
  } finally {
    if (browser) await browser.close();
    await fs.rm(scratch, { force: true, recursive: true });
  }
}

main().catch((error) => { console.error(error.message); process.exitCode = 1; });
