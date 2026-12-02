import { useEffect, useState } from "react";
import { Tag } from "./evidence";
import { display } from "./network";
import { message } from "./wallet";
interface Day {
  day: string;
  buy: string;
  sell: string;
  count: number;
}
interface Observed {
  operations: {
    mode: string;
    worker_evaluations: number;
    market_requests: number;
    ai_calls: number;
    live_rpc_calls: number;
  }[];
  modeledEconomics: {
    baseline: string;
    fresh_approvals: boolean;
    operator_cost_upper_raw: string;
    combined_modeled_lower_raw: string;
    no_trade_per_success: number;
    expired_reverts_per_success: number;
    operator_break_even_bps_on_direct_cash: number;
  }[];
  source: string;
  start: string;
  end: string;
  block: string;
  hash: string;
  pool: string;
  matchedLogs: number;
  days: Day[];
  fees: { l1_fee_wei: { p50: string }; l2_execution_wei: { p50: string } };
  poolMetrics: {
    usdt_notional_raw: string;
    internal_gap_seconds: { p50: string; max: string };
    usdt_trade_size_raw: { p50: string };
    directions: Record<string, { events: number; token1_volume_raw: string }>;
  };
  scenarios: {
    hours: number;
    participation_pct: number;
    limit_bps: number;
    orders: number;
    orders_with_fill: number;
    direct_usdt_once_raw: string;
    partial: boolean;
    max_makers: number;
    delay_seconds: number;
    min_saving_each_usdt_raw: string;
    assumed_approval_cost_each_fill_usdt_raw: string;
    margin_each_fill_usdt_raw: string;
  }[];
}
interface Fork {
  source: string;
  sourceBlock: string;
  sourceHash: string;
  contract: string;
  cases: Record<
    string,
    {
      local_tx_hash: string;
      gas_used: string;
      payer: string;
      quoter_subcalls_gas: string;
      block: string | null;
      wallet_deltas: Record<string, { WHSK: string; USDT: string }>;
    }
  >;
  approvals: { gas_used: string; payer: string }[];
}
function useReport<T>(name: string) {
  const [result, set] = useState<T | null>(null),
    [error, problem] = useState("");
  useEffect(() => {
    const ctrl = new AbortController();
    fetch("/evidence/" + name + ".json", { signal: ctrl.signal })
      .then((r) => {
        if (!r.ok || !r.headers.get("content-type")?.includes("json"))
          throw Error("Verification report unavailable");
        return r.json();
      })
      .then(set)
      .catch((e) => {
        if (!ctrl.signal.aborted) problem(message(e));
      });
    return () => ctrl.abort();
  }, [name]);
  return { result, error };
}
export function Observations() {
  const { result: r, error } = useReport<Observed>("market-30d");
  const [scenario, setScenario] = useState(0);
  if (!r) return <p>{error || "Loading market observations…"}</p>;
  const m = r.poolMetrics,
    s = r.scenarios[scenario],
    biggest = r.days.reduce((n, d) => {
      const sum = BigInt(d.buy) + BigInt(d.sell);
      return sum > n ? sum : n;
    }, 1n);
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <small>MARKET OBSERVATIONS</small>
          <h2>WHSK / USDT · 30-day volume</h2>
        </div>
        <Tag>{r.source}</Tag>
      </div>
      <div className="metric">
        {display(m.usdt_notional_raw)} <em>USDT</em>
      </div>
      <p>
        {r.start.slice(0, 10)} — {r.end.slice(0, 10)} UTC ·{" "}
        {r.matchedLogs.toLocaleString()} trades ·{" "}
        <a
          href={"https://hsk.blockscout.com/block/" + r.hash}
          target="_blank"
          rel="noreferrer"
        >
          Reference block {r.block} ↗
        </a>
      </p>
      <div className="chart observed" aria-label="Daily observed USDT volume">
        {r.days.map((d, i) => (
          <div
            className="bar-col"
            key={d.day}
            title={
              d.day +
              " · Buy " +
              display(d.buy) +
              " / Sell " +
              display(d.sell) +
              " USDT"
            }
          >
            <div className="bar">
              <i
                style={{
                  height:
                    Number((BigInt(d.sell) * 10000n) / biggest) / 100 + "%",
                }}
              />
              <b
                style={{
                  height:
                    Number((BigInt(d.buy) * 10000n) / biggest) / 100 + "%",
                }}
              />
            </div>
            <span>{i % 7 === 0 ? d.day.slice(5) : " "}</span>
          </div>
        ))}
      </div>
      <div className="legend">
        <span>● Buy</span>
        <span>● Sell</span>
      </div>
      <dl>
        <dt>Buy / sell count</dt>
        <dd>
          {m.directions.buy_token0.events} / {m.directions.sell_token0.events}
        </dd>
        <dt>Median trade value</dt>
        <dd>{display(m.usdt_trade_size_raw.p50)} USDT</dd>
        <dt>Median / longest interval</dt>
        <dd>
          {m.internal_gap_seconds.p50} / {m.internal_gap_seconds.max}s
        </dd>
        <dt>Median L1 / L2 fee per transaction</dt>
        <dd>
          {display(r.fees.l1_fee_wei.p50, 18)} /{" "}
          {display(r.fees.l2_execution_wei.p50, 18)} HSK
        </dd>
      </dl>
      <h3>
        Standing order scenarios <Tag>BACKTEST</Tag>
      </h3>
      <label>
        Simulated order terms
        <select
          value={scenario}
          onChange={(e) => setScenario(Number(e.target.value))}
        >
          {r.scenarios.map((v, i) => (
            <option key={i} value={i}>
              {v.hours}h · participation {v.participation_pct}% · limit {v.limit_bps}bp · max counterparties {v.max_makers} · delay {v.delay_seconds}s · partial{" "}
              {v.partial ? "Allowed" : "Blocked"} · minimum savings{" "}
              {display(v.min_saving_each_usdt_raw)} USDT · approval{" "}
              {display(v.assumed_approval_cost_each_fill_usdt_raw)} · margin{" "}
              {display(v.margin_each_fill_usdt_raw)}
            </option>
          ))}
        </select>
      </label>
      <dl>
        <dt>Orders with fills</dt>
        <dd>
          {s.orders_with_fill} / {s.orders} calls
        </dd>
        <dt>Direct match volume</dt>
        <dd>{display(s.direct_usdt_once_raw)} USDT</dd>
        <dt>Realized savings / operator net income</dt>
        <dd>Not measured</dd>
      </dl>
      <h3>
        Operating costs <Tag>BACKTEST</Tag>
      </h3>
      <p>
        A 24-hour replay applies simulated orders to 112 observed events.
      </p>
      <div className="tablewrap">
        <table>
          <thead>
            <tr>
              <th>Execution method</th>
              <th>Rechecks</th>
              <th>Market requests</th>
              <th>RPC calls</th>
              <th>LLM</th>
            </tr>
          </thead>
          <tbody>
            {r.operations.map((o) => (
              <tr key={o.mode}>
                <td>{o.mode}</td>
                <td>{o.worker_evaluations}</td>
                <td>{o.market_requests}</td>
                <td>{o.live_rpc_calls}</td>
                <td>{o.ai_calls}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details>
        <summary>Partial-fill cost model · block 30,592,078</summary>
        <p>
          Estimates include settlement, approvals, gas conversion and operating costs. Failure counts are assumptions per successful fill.
        </p>
        <div className="tablewrap">
          <table>
            <thead>
              <tr>
                {[
                  "Sequential DEX baseline",
                  "New approval",
                  "Unfilled / failed",
                  "Operating cost ceiling (USDT)",
                  "Estimated total floor (USDT)",
                  "Break-even (bp)",
                ].map((x) => (
                  <th key={x}>{x}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {r.modeledEconomics.map((s, i) => (
                <tr key={i}>
                  <td>{s.baseline}</td>
                  <td>{s.fresh_approvals ? "Included" : "Pre-approved"}</td>
                  <td>
                    {s.no_trade_per_success} / {s.expired_reverts_per_success}
                  </td>
                  <td>{display(s.operator_cost_upper_raw)}</td>
                  <td>{display(s.combined_modeled_lower_raw)}</td>
                  <td>{s.operator_break_even_bps_on_direct_cash}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  );
}
const names: Record<string, string> = {
  direct: "Full direct match",
  partial: "Partial match + DEX",
  multi: "Multi-order match",
  no_trade: "Insufficient savings",
  fallback: "Permitted DEX fallback",
  cancel: "On-chain cancellation",
  expired: "Expired order rejected",
};
export function ForkHistory() {
  const { result: r, error } = useReport<Fork>("settlement-fork"),
    [name, setName] = useState("partial");
  if (!r) return <p>{error || "Loading fork receipt…"}</p>;
  const c = r.cases[name];
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <small>SETTLEMENT VERIFICATION</small>
          <h2>Fork settlement receipt</h2>
        </div>
        <Tag>{r.source}</Tag>
      </div>
      <label>
        Settlement route
        <select value={name} onChange={(e) => setName(e.target.value)}>
          {Object.keys(r.cases).map((k) => (
            <option key={k} value={k}>
              {names[k] || k}
            </option>
          ))}
        </select>
      </label>
      <dl>
        <dt>HSK source block</dt>
        <dd>
          <a
            href={"https://hsk.blockscout.com/block/" + r.sourceHash}
            target="_blank"
            rel="noreferrer"
          >
            {r.sourceBlock} ↗
          </a>
        </dd>
        <dt>Fork chain / local block</dt>
        <dd>31337 / {c.block || "Unavailable"}</dd>
        <dt>Settlement contract</dt>
        <dd>
          <code>{r.contract}</code>
        </dd>
        <dt>Fork transaction hash</dt>
        <dd>
          <code>{c.local_tx_hash}</code>
        </dd>
        <dt>Gas used / quoter calls</dt>
        <dd>
          {c.gas_used} / {c.quoter_subcalls_gas} gas
        </dd>
        <dt>Gas payer</dt>
        <dd>
          <code>{c.payer}</code>
        </dd>
        <dt>Token approvals</dt>
        <dd>{r.approvals.map((a) => a.gas_used).join(" / ")} gas</dd>
        <dt>Realized savings / mainnet costs</dt>
        <dd>Not measured</dd>
      </dl>
      <div className="tablewrap">
        <table>
          <thead>
            <tr>
              <th>Fork wallet</th>
              <th>WHSK change</th>
              <th>USDT change</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(c.wallet_deltas).map(([actor, d]) => (
              <tr key={actor}>
                <td title={actor}>
                  {actor.slice(0, 10)}…{actor.slice(-4)}
                </td>
                <td>{display(d.WHSK, 18)}</td>
                <td>{display(d.USDT)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        Gas and token movements were measured on the local fork.
      </p>
    </section>
  );
}
interface TestnetReceipt {
  evidence: string;
  verifiedAtUtc: string;
  chainId: number;
  settlementContract: string;
  deployment: { transactionHash: string; blockNumber: number; status: number };
  settlement: {
    transactionHash: string;
    blockNumber: number;
    status: number;
    event: string;
    intentCommitment: string;
  };
  runtimeMatches: boolean;
  verification: { transactionsSent: number };
}
const testnetExplorer = "https://testnet-explorer.hskchain.net";
export function TestnetSettlement() {
  const { result: r, error } =
    useReport<TestnetReceipt>("institution-testnet");
  if (!r) return <p>{error || "Loading testnet receipt…"}</p>;
  const s = r.settlement;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <small>INSTITUTIONAL SETTLEMENT · HASHKEY TESTNET</small>
          <h2>Testnet settlement receipt</h2>
        </div>
        <Tag>{r.evidence}</Tag>
      </div>
      <dl>
        <dt>Chain ID</dt>
        <dd>{r.chainId}</dd>
        <dt>Settlement transaction</dt>
        <dd>
          <a
            href={testnetExplorer + "/tx/" + s.transactionHash}
            target="_blank"
            rel="noreferrer"
          >
            <code>{s.transactionHash}</code> ↗
          </a>
        </dd>
        <dt>Block / status</dt>
        <dd>
          {s.blockNumber} / {s.status === 1 ? "Success" : "Failed"} ·{" "}
          {s.event}
        </dd>
        <dt>Order commitment</dt>
        <dd>
          <code>{s.intentCommitment}</code>
        </dd>
        <dt>Settlement contract</dt>
        <dd>
          <a
            href={testnetExplorer + "/address/" + r.settlementContract}
            target="_blank"
            rel="noreferrer"
          >
            <code>{r.settlementContract}</code> ↗
          </a>
        </dd>
        <dt>Deployed code</dt>
        <dd>
          {r.runtimeMatches
            ? "Matches the compiled source"
            : "Does not match the compiled source"}
        </dd>
        <dt>Receipt checked</dt>
        <dd>
          {r.verifiedAtUtc.slice(0, 19).replace("T", " ")} UTC · read-only RPC
        </dd>
      </dl>
      <p>
        Settled by the operator script (scripts/demo/institution.py) with the
        institution's signed mandate. Test tokens only; this is not a live
        institution integration and the order was not placed from this page.
      </p>
    </section>
  );
}

interface RetailFill {
  spent: string;
  received: string;
  feeUSDT: string;
  benchmarkUSDT: string;
  cumulativeWHSK: string;
}
interface RetailTestnetReceipt {
  evidence: string;
  chainId: number;
  contract: string;
  seller: string;
  buyer: string;
  settlementTx: string;
  block: number;
  receiptStatus: number;
  route: string;
  operatorDebitWei: string;
  setupTxs: { step: string; tx: string }[];
  report: { fills: Record<string, RetailFill> };
}
const whsk = (raw: string) => display(raw, 18) + " WHSK";
const tusdt = (raw: string) => display(raw, 6) + " tUSDT";
export function RetailTestnetSettlement() {
  const { result: r, error } = useReport<RetailTestnetReceipt>("retail-testnet");
  if (!r) return <p>{error || "Loading retail testnet receipt…"}</p>;
  // The seller spends the filled WHSK and the buyer receives it, so the side follows from cumulativeWHSK.
  const fills = Object.values(r.report.fills);
  const sell = fills.find((f) => f.spent === f.cumulativeWHSK && f.received !== f.cumulativeWHSK);
  const buy = fills.find((f) => f.received === f.cumulativeWHSK && f.spent !== f.cumulativeWHSK);
  const link = (path: string, value: string) => (
    <a href={testnetExplorer + path + value} target="_blank" rel="noreferrer">
      <code>{value}</code> ↗
    </a>
  );
  return (
    <section className="panel" aria-label="Retail testnet settlement receipt">
      <div className="section-head">
        <div>
          <small>RETAIL SETTLEMENT · HASHKEY TESTNET</small>
          <h2>Retail testnet settlement receipt</h2>
        </div>
        <Tag>{r.evidence}</Tag>
      </div>
      <dl>
        <dt>Chain ID</dt>
        <dd>{r.chainId}</dd>
        <dt>Settlement transaction</dt>
        <dd>{link("/tx/", r.settlementTx)}</dd>
        <dt>Block / status / route</dt>
        <dd>
          {r.block} / {r.receiptStatus === 1 ? "Success" : "Failed"} · {r.route}
        </dd>
        <dt>Settlement contract</dt>
        <dd>{link("/address/", r.contract)}</dd>
        <dt>Operator gas</dt>
        <dd>{display(r.operatorDebitWei, 18)} HSK</dd>
      </dl>
      {sell && buy && (
        <table>
          <thead>
            <tr>
              <th>Side</th>
              <th>Gave</th>
              <th>Got</th>
              <th>DEX-only benchmark</th>
              <th>Service fee</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Seller</td>
              <td>{whsk(sell.spent)}</td>
              <td>{tusdt(sell.received)}</td>
              <td>would receive {tusdt(sell.benchmarkUSDT)}</td>
              <td>{tusdt(sell.feeUSDT)}</td>
            </tr>
            <tr>
              <td>Buyer</td>
              <td>{tusdt(buy.spent)}</td>
              <td>{whsk(buy.received)}</td>
              <td>would pay {tusdt(buy.benchmarkUSDT)}</td>
              <td>{tusdt(buy.feeUSDT)}</td>
            </tr>
          </tbody>
        </table>
      )}
      <p>
        Settled by the operator script (scripts/demo/retail_testnet.py) from two
        signed orders, plus {r.setupTxs.length} setup transactions (wrap, approvals,
        gas top-up). Test-only tUSDT and a self-seeded pool: the amounts show how
        the match settles, not the size of a real saving. The benchmark is the
        DEX quote for the same order at the quote block.
      </p>
    </section>
  );
}
