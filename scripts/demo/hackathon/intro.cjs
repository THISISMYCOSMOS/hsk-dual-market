const { createRequire } = require("node:module");
const { existsSync } = require("node:fs");
const fs = require("node:fs/promises");
const path = require("node:path");
const { recordViewport } = require("./record.cjs");

const root = path.resolve(__dirname, "../../..");
const { chromium } = createRequire(path.join(root, "frontend/package.json"))("playwright");

async function main() {
  const base = new URL(process.env.HSK_CAPTURE_URL || "http://127.0.0.1:5189/");
  if (base.protocol !== "http:" || !["localhost", "127.0.0.1", "[::1]"].includes(base.hostname))
    throw Error("The intro capture uses only a loopback workspace.");
  const folder = path.resolve(process.argv[2] || "/private/tmp/hsk-hackathon/intro");
  await fs.mkdir(folder, { recursive: true });
  const chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN || (existsSync(chrome) ? chrome : undefined) });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(base.href);
    const institutional = page.getByRole("button", { name: "Institutional", exact: true });
    await institutional.waitFor();
    const record = await recordViewport(page, path.join(folder, "intro.mp4"));
    try {
      await page.waitForTimeout(2200);
      await institutional.click();
      await page.getByRole("button", { name: "Place order", exact: true }).waitFor();
      await page.screenshot({ path: path.join(folder, "institution-home.png") });
      await page.waitForTimeout(3200);
    } finally {
      await record.finish();
    }
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error.message); process.exitCode = 1; });
