const { createRequire } = require("node:module");
const path = require("node:path");
const fs = require("node:fs/promises");
const os = require("node:os");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { randomBytes, createHash } = require("node:crypto");
const root = path.resolve(__dirname,"../..");
const local = createRequire(path.join(root,"frontend/package.json"));
const { test, expect } = local("@playwright/test");
const { generatePrivateKey, privateKeyToAccount } = local("viem/accounts");

test("dedicated institutional console signs, previews and settles only the selected plan", async ({browser}) => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(),"hsk-private-ui-"));
  const owners = [privateKeyToAccount(generatePrivateKey()), privateKeyToAccount(generatePrivateKey())];
  const tokens = owners.map(()=>randomBytes(32).toString("hex"));
  const principals = Object.fromEntries(owners.map((owner,i)=>[
    createHash("sha256").update(tokens[i]).digest("hex"),{owner:owner.address,role:"trader"}
  ]));
  const key = path.join(dir,"key"), config = path.join(dir,"config");
  await fs.writeFile(key,randomBytes(32).toString("hex"),{mode:0o600});
  await fs.writeFile(config, JSON.stringify({scope:"private-browser",principals,legCost:1,operatorCost:2,minimumProfit:0,
    balances:{[owners[0].address]:{WHSK:100},[owners[1].address]:{USDT:20000}}}),{mode:0o600});
  const server = spawn(path.join(root,".runtime/venv/bin/uvicorn"),["backend.app.institutional.service:create_app",
    "--factory","--host","127.0.0.1","--port","0","--no-access-log"],{cwd:root,env:{...process.env,
    HSK_INSTITUTION_CONFIG:config,HSK_INSTITUTION_KEY_FILE:key,HSK_INSTITUTION_DB:path.join(dir,"book.db")}});
  const stopped = once(server,"exit");
  try {
    const url = await new Promise((resolve,reject)=>{
      server.stderr.on("data",chunk=>{const match=String(chunk).match(/http:\/\/127\.0\.0\.1:\d+/);if(match)resolve(match[0]);});
      server.once("exit",()=>reject(Error("Institution server exited")));
    });
    const pages=[];
    for(const [i,owner] of owners.entries()){
      const page=await browser.newPage();
      pages.push(page);
      await page.exposeFunction("testWallet",async({method,params})=>{
        if(method==="eth_requestAccounts")return [owner.address];
        if(method==="personal_sign")return owner.signMessage({message:{raw:params[0]}});
        throw Error("Unexpected wallet operation");
      });
      await page.addInitScript(()=>{ window.ethereum={request:args=>window.testWallet(args)} });
      await page.goto(url);
      await page.getByLabel("접근 토큰").fill(tokens[i]);
      await page.getByLabel("방향").selectOption(i?"BUY":"SELL");
      await page.getByLabel("수량 (lot)").fill("100");
      await page.getByLabel("lot당 한도").fill(i?"120":"100");
      await page.getByLabel("최대 총비용").fill("10");
      await page.getByLabel("최대 서비스 수수료").fill("5");
      await page.getByLabel("승인된 상대 주소").fill(owners[1-i].address);
      await page.getByLabel("정산 계정").fill(owner.address);
      await page.getByLabel("만료 일시").fill("2099-01-01T12:00");
      await page.getByRole("button",{name:"지갑 서명 후 등록"}).click();
      await expect(page.getByLabel("주문 ID")).toHaveValue(/^0x[0-9a-f]{64}$/);
    }
    await pages[0].getByRole("button",{name:"체결 예상"}).click();
    await expect(pages[0].locator("#output")).toContainText("PREVIEW");
    await pages[0].getByRole("button",{name:"모의 정산"}).click();
    await expect(pages[0].locator("#output")).toContainText("MOCK_SETTLED");
    await pages[1].getByRole("button",{name:"조회",exact:true}).click();
    await expect(pages[1].locator("#output")).toContainText('"remaining": 0');
    for(const page of pages)await page.close();
  } finally {
    server.kill("SIGTERM");
    await stopped;
    await fs.rm(dir,{recursive:true,force:true});
  }
});
