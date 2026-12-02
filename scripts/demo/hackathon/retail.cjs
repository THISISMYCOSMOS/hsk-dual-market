const assert = require('node:assert/strict');
const { createRequire } = require('node:module');
const fs = require('node:fs/promises');
const path = require('node:path');
const { installEnglishOrderStatus, recordViewport } = require('./record.cjs');

const frontend = createRequire(path.resolve(__dirname, '../../../frontend/package.json'));
const { chromium, expect } = frontend('@playwright/test');
const { privateKeyToAccount } = frontend('viem/accounts');
const { formatUnits } = frontend('viem');
const [origin, out] = process.argv.slice(2);
assert.match(origin, /^http:\/\/127\.0\.0\.1:[0-9]+$/);

const cases = [
  { id: 'case1', title: 'Full direct market match', buyerQuantity: '1000', sellerFloor: '0.080', buyerCeiling: '0.082', buyerFeeCap: '0.005', buyerSaving: '0.01', residual: false },
  { id: 'case2', title: 'Direct matching with a HSKSwap remainder', buyerQuantity: '600', sellerFloor: '0.080', buyerCeiling: '0.082', buyerFeeCap: '0.004', buyerSaving: '0.01', residual: true },
  { id: 'case3', title: 'Price selection within both signed limits', buyerQuantity: '1000', sellerFloor: '0.08070', buyerCeiling: '0.08180', buyerFeeCap: '0.0012', buyerSaving: '0.34', residual: false },
];

async function json(route, options) {
  const response = await fetch(origin + '/engine' + route, options);
  if (!response.ok) throw new Error(`${route} returned ${response.status}`);
  return response.json();
}

function post(body) {
  return { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
}

async function newTrader(context, traders, manifest) {
  const page = await context.newPage();
  let role = 'buyer';
  await page.exposeFunction('forkWallet', async ({ method, params = [] }) => {
    const account = traders[role];
    if (method === 'eth_requestAccounts' || method === 'eth_accounts') return [account.address];
    if (method === 'eth_signTypedData_v4') {
      const payload = JSON.parse(params[1]);
      assert.equal(params[0].toLowerCase(), account.address.toLowerCase());
      assert.equal(Number(payload.domain.chainId), 31337);
      if (payload.primaryType === 'SandboxOrder') {
        assert.equal(payload.domain.name, 'HSK Smart Execution Sandbox');
        assert.equal(payload.domain.verifyingContract.toLowerCase(), '0x0000000000000000000000000000000000000001');
        assert.equal(payload.message.maker.toLowerCase(), account.address.toLowerCase());
      } else {
        assert.equal(payload.primaryType, 'Order');
        assert.equal(payload.domain.name, 'HSK Smart Execution');
        assert.equal(payload.domain.verifyingContract.toLowerCase(), manifest.contract.toLowerCase());
        assert.equal(payload.message.owner.toLowerCase(), account.address.toLowerCase());
      }
      return account.signTypedData(payload);
    }
    const result = await json('/capture/rpc', post({ method, params }));
    if (result.error) throw new Error(result.error.message);
    return result.result;
  });
  await page.addInitScript(() => {
    window.ethereum = { request: (args) => window.forkWallet(args), on() {}, removeListener() {} };
  });
  return { page, sell: () => { role = 'seller'; } };
}

async function installRecordedCursor(page) {
  await page.addInitScript(() => {
    window.addEventListener('DOMContentLoaded', () => {
      // Chromium's screencast omits the system cursor. Draw it at the real pointer position.
      const cursor = document.createElement('div');
      cursor.setAttribute('aria-hidden', 'true');
      cursor.setAttribute('data-recorded-pointer', '');
      Object.assign(cursor.style, {
        position: 'fixed', top: '0', left: '0', width: '16px', height: '23px',
        pointerEvents: 'none', zIndex: '2147483647', visibility: 'hidden',
        background: '#f7fafd', filter: 'drop-shadow(1px 1px 2px #101617)',
        clipPath: 'polygon(0 0, 0 82%, 30% 57%, 55% 100%, 70% 90%, 46% 53%, 92% 53%)',
      });
      document.body.append(cursor);
      window.addEventListener('pointermove', (event) => {
        cursor.style.visibility = 'visible';
        cursor.style.transform = `translate(${event.clientX}px, ${event.clientY}px)`;
        cursor.dataset.x = event.clientX;
        cursor.dataset.y = event.clientY;
      }, { passive: true });
    }, { once: true });
  });
}

function recordedPointer(page) {
  let position = { x: 0, y: 0 };
  return {
    async moveTo(target) {
      await target.scrollIntoViewIfNeeded();
      const bounds = await target.boundingBox();
      assert(bounds, 'Cannot move the pointer to an offscreen control');
      const next = { x: bounds.x + bounds.width * 0.48, y: bounds.y + bounds.height * 0.54 };
      const start = await page.locator('[data-recorded-pointer]').evaluate((cursor) => ({
        x: Number(cursor.dataset.x ?? 0), y: Number(cursor.dataset.y ?? 0),
      }));
      // Small steps keep the movement visible in the recording at normal speed.
      for (let i = 1; i <= 14; i++) {
        const progress = i / 14;
        const eased = progress * progress * (3 - 2 * progress);
        await page.mouse.move(
          start.x + (next.x - start.x) * eased,
          start.y + (next.y - start.y) * eased + 8 * Math.sin(progress * Math.PI),
        );
        await page.waitForTimeout(25);
      }
      position = next;
    },
    click: () => page.mouse.click(position.x, position.y, { delay: 65 }),
  };
}

function response(page, path, method) {
  return page.waitForResponse((reply) => reply.url().endsWith(path) && reply.request().method() === method, { timeout: 30000 });
}

function condition(row, labels) {
  return {
    role: labels.get(row.orderId) || 'other',
    fixedWHSK: formatUnits(BigInt(row.cumulativeWHSK), 18),
    usdtSpent: labels.get(row.orderId) === 'buyer' ? formatUnits(BigInt(row.spent), 6) : null,
    usdtReceived: labels.get(row.orderId) === 'seller' ? formatUnits(BigInt(row.received), 6) : null,
    serviceFeeUSDT: formatUnits(BigInt(row.feeUSDT), 6),
    benchmarkUSDT: formatUnits(BigInt(row.benchmarkUSDT), 6),
  };
}

const cash = (amount) => amount == null ? null : formatUnits(BigInt(amount), 6);
const whsk = (amount) => amount == null ? null : formatUnits(BigInt(amount), 18);

function candidate(row, roles) {
  return {
    kind: row.kind, eligible: row.eligible, reason: row.reason,
    totalEstimatedSavingsUSDT: cash(row.totalConservativeSavingUSDT),
    whsk: whsk(row.fixedFilled), dexWHSK: whsk(row.dexFixed),
    serviceFeeCapacityUSDT: cash(row.feeUpper), serviceFeeRequiredUSDT: cash(row.feeLower),
    legs: (row.fills || []).map((fill) => ({ role: roles.get(fill.orderId) || 'other', whsk: whsk(fill.fixed), usdt: cash(fill.cash) })),
    sides: (row.savings || []).map((side) => ({
      role: roles.get(side.orderId) || 'other', dexBenchmarkGrossUSDT: cash(side.dexGross),
      routeGrossUSDT: cash(side.gross), estimatedNetSavingsUSDT: cash(side.conservativeSaving),
      signedFeeCapUSDT: cash(side.signedFeeCap),
      signedMinSavingUSDT: cash(side.minimumSaving),
      costBoundsUSDT: Object.fromEntries(Object.entries(side.costs || {}).map(([name, value]) => [name, cash(value)])),
    })),
  };
}

async function capture(browser, traders, manifest, item) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const { page, sell } = await newTrader(context, traders, manifest);
  await page.addInitScript(installEnglishOrderStatus);
  await installRecordedCursor(page);
  const pointer = recordedPointer(page);
  const recorder = await recordViewport(page, path.join(out, `${item.id}.mp4`));
  const markers = {};
  let summary;
  function mark(label) {
    markers[label] = { atSeconds: Number(recorder.time().toFixed(3)) };
  }
  async function scene(label) {
    const filename = `${item.id}-${label}.png`;
    mark(label);
    markers[label].filename = filename;
    assert.doesNotMatch(await page.locator('main').innerText(), /[가-힣]/, 'English capture contains Korean copy');
    await page.screenshot({ path: path.join(out, filename), animations: 'disabled' });
    await page.waitForTimeout(450);
  }
  try {
    await page.goto(origin);
    await page.getByRole('group', { name: 'Order side' }).getByRole('button', { name: 'Buy', exact: true }).click();
    const limit = page.getByRole('button', { name: 'Limit', exact: true });
    await limit.click();
    const buyer = page.getByRole('region', { name: 'Retail pre-order' });
    await buyer.getByLabel('Side', { exact: true }).selectOption('BUY');
    await buyer.getByLabel('Quantity (WHSK)', { exact: true }).fill(item.buyerQuantity);
    const buyerPrice = buyer.getByLabel(/^Maximum purchase price/);
    await pointer.moveTo(buyerPrice);
    await pointer.click();
    await buyerPrice.press(process.platform === 'darwin' ? 'Meta+A' : 'Control+A');
    mark('buyerPriceTyping');
    await buyerPrice.pressSequentially(item.buyerCeiling, { delay: 220 });
    await expect(buyerPrice).toHaveValue(item.buyerCeiling);
    mark('buyerPriceEntered');
    await page.waitForTimeout(650);
    await buyer.getByText('Execution settings', { exact: true }).click();
    await buyer.getByLabel('Maximum service fee (USDT)', { exact: true }).fill(item.buyerFeeCap);
    await buyer.getByLabel('Maximum cost (USDT)', { exact: true }).fill('0.05');
    await buyer.getByLabel('Minimum savings (USDT)', { exact: true }).fill(item.buyerSaving);
    await buyer.getByText('Execution settings', { exact: true }).click();
    await buyer.getByRole('button', { name: 'Connect wallet' }).click();
    await expect(buyer.getByRole('button', { name: /Disconnect/ })).toBeVisible();
    await buyer.getByRole('button', { name: 'Review order' }).click();
    await expect(buyer.getByRole('button', { name: 'Sign & place order' })).toBeVisible({ timeout: 25000 });
    await scene('buyer');
    const [buyerResponse] = await Promise.all([
      response(page, '/orders', 'POST'), buyer.getByRole('button', { name: 'Sign & place order' }).click(),
    ]);
    assert.equal(buyerResponse.ok(), true);
    const buyerOrder = await buyerResponse.json();
    await expect(page.getByRole('region', { name: 'Your conditional orders' })).toContainText('Pending');

    sell();
    const market = page.getByRole('button', { name: 'Market', exact: true });
    const seller = page.getByRole('region', { name: 'Order entry' });
    mark('humanStart');
    await pointer.moveTo(market);
    await page.waitForTimeout(200);
    await pointer.click();
    mark('marketSelected');
    await expect(seller.getByRole('button', { name: 'Buy', exact: true })).toHaveAttribute('aria-pressed', 'true');
    await page.waitForTimeout(450);
    const sellButton = seller.getByRole('button', { name: 'Sell', exact: true });
    mark('sellChoice');
    await pointer.moveTo(sellButton);
    await page.waitForTimeout(190);
    await pointer.click();
    await expect(sellButton).toHaveAttribute('aria-pressed', 'true');
    mark('sellSelected');
    await expect(seller.getByLabel('WHSK quantity', { exact: true })).toHaveValue('1,000');
    await page.waitForTimeout(700);
    const sellerPrice = seller.getByLabel(/^Minimum sale price/);
    await pointer.moveTo(sellerPrice);
    await page.waitForTimeout(200);
    await pointer.click();
    await expect(sellerPrice).toBeFocused();
    mark('priceFocused');
    await page.waitForTimeout(280);
    await sellerPrice.press(process.platform === 'darwin' ? 'Meta+A' : 'Control+A');
    await sellerPrice.press('Backspace');
    await page.waitForTimeout(440);
    mark('priceTyping');
    await sellerPrice.pressSequentially(item.sellerFloor, { delay: 260 });
    await expect(sellerPrice).toHaveValue(item.sellerFloor);
    mark('priceEntered');
    await page.waitForTimeout(1250);
    mark('humanEnd');
    await seller.getByText('Execution settings', { exact: true }).click();
    await seller.getByLabel('Maximum cost (USDT)', { exact: true }).fill('0.05');
    await seller.getByLabel('Minimum savings (USDT)', { exact: true }).fill('0.01');
    const residual = seller.getByRole('checkbox', { name: 'Allow residual HSKSwap trade' });
    await pointer.moveTo(residual);
    mark('dexChoice');
    await page.waitForTimeout(550);
    await residual.setChecked(item.residual);
    mark('dexSelected');
    await page.waitForTimeout(450);
    await seller.getByText('Execution settings', { exact: true }).click();
    await scene('seller');
    const preview = await json('/retail/route-preview', post({
      side: 'Sell', amount: '1000', limitPrice: item.sellerFloor,
      maxCost: '0.05', maxServiceFee: '0', minSaving: '0.01', allowDex: item.residual,
    }));
    assert.equal(preview.status, 'Route Found', JSON.stringify({ status: preview.status, details: preview.details }));
    const assistant = page.getByRole('complementary', { name: 'Order assistant', exact: true });
    await assistant.getByRole('textbox', { name: /Ask about your order/ })
      .fill('Compare direct, DEX and hybrid routes for selling 1,000 WHSK.');
    await assistant.getByRole('button', { name: 'Send', exact: true }).click();
    await expect(assistant.getByText('Selected route', { exact: true }).last()).toBeVisible({ timeout: 30000 });
    await expect(assistant.getByText(item.residual ? 'HYBRID_MATCH' : 'DIRECT_MATCH', { exact: true }).last())
      .toBeVisible({ timeout: 30000 });
    await scene('quote');
    const result = page.getByRole('region', { name: 'Trade result' });
    const order = seller.getByRole('button', { name: 'Order', exact: true });
    await expect(order).toBeEnabled();
    await pointer.moveTo(order);
    mark('beforeOrder');
    await page.waitForTimeout(1050);
    const [sellerResponse] = await Promise.all([
      response(page, '/orders', 'POST'), (async () => {
        mark('orderClick');
        await pointer.click();
      })(),
    ]);
    assert.equal(sellerResponse.ok(), true);
    const sellerOrder = await sellerResponse.json();
    await expect(result.getByText('Transaction hash', { exact: true })).toBeVisible({ timeout: 30000 });
    await scene('confirmed');
    await page.waitForTimeout(1700);

    const execution = (await json('/executions')).find((row) =>
      row.receipt?.participants.some((p) => p.orderId === sellerOrder.orderId));
    assert.equal(execution?.status, 'FORK_CONFIRMED');
    const comparison = (await json(`/executions/${execution.id}/comparison`)).comparison;
    const receipt = await json(`/executions/${execution.id}/receipt`);
    const canonical = await json(`/capture/transaction/${receipt.transactionHash}`);
    assert.equal(canonical.status, 1);
    assert.equal(canonical.chainId, 31337);
    assert.equal(canonical.blockHash.toLowerCase(), receipt.blockHash.toLowerCase());
    const roles = new Map([[buyerOrder.orderId, 'buyer'], [sellerOrder.orderId, 'seller']]);
    const selected = candidate(comparison.selected, roles);
    assert(selected.sides.length >= 2 && selected.sides.every((p) => Number(p.estimatedNetSavingsUSDT) > 0));
    assert.equal(selected.kind, item.residual ? 'HYBRID_MATCH' : 'DIRECT_MATCH');
    assert.equal(selected.dexWHSK, item.residual ? '400' : '0');
    assert.equal(selected.legs.length, 1);
    const resultReceipt = await json(`/retail/orders/${sellerOrder.orderId}/result`);
    const resultRows = receipt.participants.map((p) => condition(p, roles));
    const direct = selected.legs[0];
    const fillRate = direct ? Number(direct.usdt) / Number(direct.whsk) : null;
    const midpoint = (Number(item.sellerFloor) + Number(item.buyerCeiling)) / 2;
    assert(fillRate >= Number(item.sellerFloor) && fillRate <= Number(item.buyerCeiling));
    if (item.id === 'case3') {
      assert(Math.abs(fillRate - midpoint) > 0.000001);
      assert.equal(selected.sides.find((side) => side.role === 'buyer').estimatedNetSavingsUSDT, item.buyerSaving);
    }
    summary = {
      ...item, sellerQuantity: '1000', markers,
      preview: { total: preview.total, seller: preview.seller, buyer: preview.buyer, legs: preview.legs, routeCosts: preview.routeCosts },
      round: { block: comparison.blockNumber, hash: comparison.blockHash, evidence: comparison.evidence },
      dexBenchmark: candidate(comparison.candidates.find((r) => r.kind === 'DEX_ONLY'), roles),
      alternatives: comparison.candidates.map((r) => candidate(r, roles)),
      selected, priceUSDTperWHSK: fillRate, midpointUSDTperWHSK: midpoint,
      receipt: { ...canonical, participants: resultRows, uiStatus: resultReceipt.status, uiLegs: resultReceipt.legs },
    };
  } finally {
    try {
      await recorder.finish();
      if (summary) summary.video = `${item.id}.mp4`;
    } catch (error) {
      if (summary) summary.videoEncodingFailed = true;
      console.error(`${item.id} mp4 encoder: ${error.message.split('\n')[0]}`);
    }
    await context.close();
  }
  return summary;
}

async function main() {
  const status = await json('/agent/status');
  assert.equal(status.mode, 'FORK');
  assert.equal(status.mainnetBroadcastEnabled, false);
  const manifest = await json('/integration/fork');
  assert.equal(manifest.chainId, 31337);
  const traders = {};
  for (const role of ['seller', 'buyer']) {
    const name = `HSK_CAPTURE_${role.toUpperCase()}_KEY`;
    traders[role] = privateKeyToAccount(process.env[name]);
    delete process.env[name];
  }
  const bin = process.env.CHROME_BIN || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
  const executablePath = await fs.access(bin).then(() => bin, () => undefined);
  const browser = await chromium.launch({ executablePath, headless: true });
  const evidence = { chainId: manifest.chainId, upstreamBlock: manifest.upstreamBlock, upstreamHash: manifest.anchor,
    executionVenue: manifest.executionVenue, costEvidence: manifest.costEvidence, cases: [], failures: [] };
  const save = () => fs.writeFile(path.join(out, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n');
  try {
    for (const item of cases) {
      try {
        const result = await capture(browser, traders, manifest, item);
        evidence.cases.push(result);
        console.log(`${item.id} ${result.selected.kind} ${result.receipt.transactionHash}`);
      } catch (error) {
        evidence.failures.push({ case: item.id, reason: error.message });
        console.error(`${item.id} ${error.message}`);
      }
      await save();
    }
  } finally {
    await browser.close();
  }
  if (evidence.failures.length) process.exitCode = 1;
}

main().catch((error) => { console.error(error.message); process.exitCode = 1; });
