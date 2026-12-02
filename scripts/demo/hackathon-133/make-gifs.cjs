// Builds the README GIFs from the raw (subtitle-free) captures: width 960, palettegen/paletteuse.
// Usage: node scripts/demo/hackathon-133/make-gifs.cjs CAPTURE_DIR OUT_DIR [FPS]   (ffmpeg on PATH)
const { execFileSync } = require("node:child_process");
const path = require("node:path");
const cap = path.resolve(process.argv[2]);
const out = path.resolve(process.argv[3]);
const fps = Number(process.argv[4] || 12);
const gifs = {
  "copilot-pool": [["local/local.mp4", 4.6, 7.4], ["local/local.mp4", 22.1, 27.3]],
  "draft-apply": [["local/local.mp4", 38.4, 39.9], ["local/local.mp4", 41.4, 43.4], ["local/local.mp4", 45.2, 47.7]],
  "receipt-to-explorer": [["testnet/card.mp4", 26.5, 30.4], ["testnet/explorer-v2.mp4", 0.2, 3.9]],
};
for (const [name, parts] of Object.entries(gifs)) {
  const args = ["-nostdin", "-v", "error", "-y"];
  parts.forEach(([f]) => args.push("-i", path.join(cap, f)));
  const trims = parts.map(([, s, e], i) => `[${i}:v]trim=start=${s}:end=${e},setpts=PTS-STARTPTS,fps=${fps},scale=960:-1:flags=lanczos[v${i}]`);
  const chain = `${trims.join(";")};${parts.map((_, i) => `[v${i}]`).join("")}concat=n=${parts.length}:v=1[c];[c]split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle`;
  args.push("-filter_complex", chain, "-loop", "0", path.join(out, name + ".gif"));
  execFileSync("ffmpeg", args, { stdio: "inherit" });
}
