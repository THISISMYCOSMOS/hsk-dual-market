import { useState } from "react";
import { display } from "./network";
export interface Candidate {
  route: string;
  eligible: boolean;
  exclusion: string | null;
  legs: { source: string; whsk_raw: string; usdt_raw: string }[];
  a_net_usdt_raw: string | null;
  a_gain_raw: string | null;
  b_gain_raw: string | null;
  fee_paid_by_A_raw: string;
}
export interface Plan {
  side: string;
  route: string;
  amount_raw: string;
  full_raw: string;
  candidates: Candidate[];
}
interface Day {
  day: string;
  buy: string;
  sell: string;
  count: number;
}
export interface Evidence {
  version: string;
  market: { matchedLogs: number; accepted: number; days: Day[] };
  scenarios: { plans: Record<string, Plan> };
  quotes: {
    block: number;
    block_hash: string;
    timestamp_utc: string;
    quotes: {
      id: string;
      kind: string;
      amount_in_raw: string;
      amount_out_raw: string;
    }[];
  };
}
const compact = (v: bigint) => (v / 1000000n).toLocaleString("en-US");
export function Market({ data }: { data: Evidence }) {
  const { days, matchedLogs } = data.market;
  const peak = days.reduce((n, r) => {
    const x = BigInt(r.buy) + BigInt(r.sell);
    return x > n ? x : n;
  }, 1n);
  const total = days.reduce((n, r) => n + BigInt(r.buy) + BigInt(r.sell), 0n);
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <small>MARKET ACTIVITY</small>
          <h2>DEX volume</h2>
        </div>
        <Tag>BACKTEST</Tag>
      </div>
      <div className="metric">
        {compact(total)} <em>USDT</em>
      </div>
      <p>
        {days[0].day} — {days.at(-1)?.day} UTC · {matchedLogs} archived swaps
      </p>
      <div className="chart" aria-label="Daily buy and sell volume">
        {days.map((r) => (
          <div
            className="bar-col"
            key={r.day}
            title={
              r.day +
              " · Buy " +
              display(r.buy) +
              " / Sell " +
              display(r.sell) +
              " USDT"
            }
          >
            <div className="bar">
              <i
                style={{
                  height: Number((BigInt(r.sell) * 10000n) / peak) / 100 + "%",
                }}
              />
              <b
                style={{
                  height: Number((BigInt(r.buy) * 10000n) / peak) / 100 + "%",
                }}
              />
            </div>
            <span>{r.day.slice(5)}</span>
          </div>
        ))}
      </div>
      <div className="legend">
        <span>● Buy</span>
        <span>● Sell</span>
      </div>
    </section>
  );
}
export const Tag = ({ children }: { children: React.ReactNode }) => (
  <span className="tag">{children}</span>
);
const names: Record<string, string> = {
  "direct+dex": "Direct match + DEX",
  dex: "DEX only",
  no_fill: "Remain unfilled",
};
const reasons: Record<string, string> = {
  cost_exceeds_surplus: "Additional costs exceed potential savings",
  absent: "No opposite order",
  A_signed_limit: "Order price limit not met",
  B_signed_limit: "Counterparty price limit not met",
  participant_worse_than_baseline: "Participant benchmark not met",
};
export function Simulation({ data }: { data: Evidence }) {
  const [scenario, setScenario] = useState("direct");
  const plan = data.scenarios.plans[scenario];
  return (
    <div className="panel">
      <div className="section-head">
        <div>
          <small>ARCHIVED SIMULATION</small>
          <h2>Compare execution candidates</h2>
        </div>
        <Tag>Historical simulation</Tag>
      </div>
      <label>
        Verification scenario
        <select value={scenario} onChange={(e) => setScenario(e.target.value)}>
          {Object.entries({
            direct: "Sell · 600 direct + 400 DEX",
            buy_direct: "Buy · acquire exact quantity",
            too_costly: "Excess cost",
            no_opposite: "No opposite order",
            no_fill: "Price limit not met",
          }).map(([id, t]) => (
            <option key={id} value={id}>
              {t}
            </option>
          ))}
        </select>
      </label>
      <dl>
        <dt>Comparison quantity</dt>
        <dd>{display(plan.amount_raw, 18)} WHSK</dd>
        <dt>Full-size DEX baseline</dt>
        <dd>{display(plan.full_raw)} USDT</dd>
        <dt>Search result</dt>
        <dd>{names[plan.route]}</dd>
      </dl>
      <div className="tablewrap">
        <table>
          <thead>
            <tr>
              <th>Candidate</th>
              <th>WHSK filled · route</th>
              <th>A received/spent</th>
              <th>A delta</th>
              <th>B delta</th>
              <th>A fee</th>
              <th>Decision</th>
            </tr>
          </thead>
          <tbody>
            {plan.candidates.filter((candidate) => candidate.route in names).map((c) => (
                <tr key={c.route}>
                  <th>{names[c.route]}</th>
                  <td>
                    {c.legs
                      .map(
                        (l) =>
                          display(l.whsk_raw, 18) +
                          " " +
                          (l.source === "fixed_DEX" ? "DEX" : "Direct"),
                      )
                      .join(" + ") || "0"}
                  </td>
                  <td>{display(c.a_net_usdt_raw)}</td>
                  <td>{display(c.a_gain_raw)}</td>
                  <td>{display(c.b_gain_raw)}</td>
                  <td>{display(c.fee_paid_by_A_raw)}</td>
                  <td>
                    {c.exclusion
                      ? reasons[c.exclusion] || c.exclusion
                      : c.route === plan.route
                        ? "Selected"
                        : "Alternative"}
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
      <p>
        Amounts in USDT use fixed quotes and simulated fees. Actual gas, operating costs and realized savings are unmeasured.
      </p>
    </div>
  );
}
export function Analytics({ data }: { data: Evidence }) {
  return (
    <>
      <Market data={data} />
      <section className="panel">
        <div className="section-head">
          <h2>Archived block quote replay</h2>
          <Tag>BACKTEST</Tag>
        </div>
        <p>
          Block {data.quotes.block} · {data.quotes.timestamp_utc}
        </p>
        <code>{data.quotes.block_hash}</code>
        <dl>
          {data.quotes.quotes.map((q) => (
            <div className="dlrow" key={q.id}>
              <dt>{q.id}</dt>
              <dd>
                {q.kind === "exact_input"
                  ? display(q.amount_in_raw, 18) +
                    " WHSK → " +
                    display(q.amount_out_raw) +
                    " USDT"
                  : display(q.amount_in_raw) +
                    " USDT → " +
                    display(q.amount_out_raw, 18) +
                    " WHSK"}
              </dd>
            </div>
          ))}
        </dl>
        <p>
          Archived logs {data.market.matchedLogs} records, of which{" "}
          {data.market.accepted} matched the historical filters. Simulated fill rates and monthly realized savings are unmeasured.
        </p>
      </section>
    </>
  );
}
