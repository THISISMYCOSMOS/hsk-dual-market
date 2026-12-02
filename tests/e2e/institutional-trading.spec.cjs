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

test("unified institutional desk signs, previews and settles the approved plan", async ({browser}) => {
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
    "--factory","--host","127.0.0.1","--port","18770","--no-access-log"],{cwd:root,env:{...process.env,
    HSK_INSTITUTION_CONFIG:config,HSK_INSTITUTION_KEY_FILE:key,HSK_INSTITUTION_DB:path.join(dir,"book.db")}});
  const stopped = once(server,"exit");
  try {
    await new Promise((resolve,reject)=>{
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
      await page.goto("http://127.0.0.1:5188/");
      await page.getByRole("button",{name:"Institutional",exact:true}).click();
      await page.getByRole("button",{name:"Signed limit",exact:true}).click();
      await expect(page.getByLabel("Quantity (lots)")).toBeEditable();
      await expect(page.getByRole("button",{name:"Execution activity",exact:true})).toHaveCount(0);
      await expect(page.getByRole("button",{name:"Private order desk",exact:true})).toHaveCount(0);
      await page.getByRole("button",{name:"Connect account",exact:true}).click();
      const tokenField = page.getByLabel("Access token");
      await tokenField.fill(tokens[i]);
      await page.getByRole("button",{name:"Show token",exact:true}).click();
      await expect(tokenField).toHaveAttribute("type","text");
      await page.getByRole("button",{name:"Hide token",exact:true}).click();
      await page.getByRole("button",{name:"Connect session"}).click();
      await page.getByRole("group",{name:"Order side"}).getByRole("button",{name:i?"Buy":"Sell",exact:true}).click();
      await page.getByLabel("Quantity (lots)").fill("100");
      await page.getByLabel("Limit per lot").fill(i?"0.00012":"0.0001");
      await page.getByLabel("Maximum total cost").fill("0.00001");
      await page.getByLabel("Maximum service fee").fill("0.000005");
      await page.getByLabel("Approved peers").fill(owners[1-i].address);
      await page.getByLabel("Expiry (local time)").fill("2099-01-01T12:00");
      await page.getByRole("button",{name:"Sign and register order"}).click();
      await expect(page.getByLabel("Order ID",{exact:true})).toHaveValue(/^0x[0-9a-f]{64}$/);
    }
    const seller=pages[0];
    await seller.getByRole("button",{name:"Retail",exact:true}).click();
    await seller.getByRole("button",{name:"Institutional",exact:true}).click();
    await expect(seller.getByLabel("Order ID",{exact:true})).toHaveValue(/^0x[0-9a-f]{64}$/);
    await seller.getByRole("button",{name:"Funding",exact:true}).click();
    await seller.getByLabel("Target cash balance").fill("0.01");
    await seller.getByLabel("Deadline").fill("2099-01-01T12:00");
    await seller.getByRole("button",{name:"Calculate funding plan"}).click();
    await expect(seller.getByText("Target achievable")).toBeVisible();
    await seller.getByRole("button",{name:"Review goal with AI"}).click();
    await expect(seller.getByText("Model unavailable",{exact:false})).toBeVisible();
    await seller.getByRole("button",{name:"Orders",exact:true}).click();
    await seller.getByRole("button",{name:"Preview settlement"}).click();
    await seller.getByRole("button",{name:"Confirm settlement"}).click();
    await expect(seller.getByText("Settlement confirmed.")).toBeVisible();
    await pages[1].getByRole("button",{name:"Load order"}).click();
    await expect(pages[1].getByRole("heading",{name:"Fill receipt"})).toBeVisible();
    await expect(seller.locator("main")).not.toContainText(/[가-힣]/);
    for(const page of pages)await page.close();
  } finally {
    server.kill("SIGTERM");
    await stopped;
    await fs.rm(dir,{recursive:true,force:true});
  }
});
