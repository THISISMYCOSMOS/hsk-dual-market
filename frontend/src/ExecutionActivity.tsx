import { useEffect, useState } from "react";
import { AgentQuery } from "./AgentQuery";
import { api } from "./engine";
import { display } from "./network";
import "./executionActivity.css";

type Route = {
  kind: string;
  fixedFilled: string;
  dexFixed: string;
  eligible: boolean;
  reason: string | null;
  netSavingsMicroUSDT: string | null;
};

export type ActivityQuote = {
  id: number;
  blockNumber: string;
  evidence: string;
  combinationsChecked: number;
  truncated: boolean;
  candidateCount: number;
  selected: Route | null;
  candidates: Route[];
};

type Settlement = {
  id: number;
  quoteId: number;
  status: string;
  route: Route;
  transactionHash: string | null;
  gasUnits: string | null;
};

type ActivityEvent = {
  id: number;
  at: number;
  kind: string;
  data: {
    orders?: number;
    quoteId?: string;
    executionId?: string;
    llmCalls?: number;
    tokens?: number;
    latencyMs?: number;
    plannerError?: string;
  };
};

type Snapshot = {
  network: string;
  chainId: number | null;
  action: string;
  healthy: boolean;
  quotes: ActivityQuote[];
  settlements: Settlement[];
  events: ActivityEvent[];
};

const networkNames: Record<string, string> = {
  MAINNET_FORK: "HSK Mainnet Fork",
  MAINNET: "HashKey Chain",
  TESTNET: "HSK Testnet",
  MOCK: "Internal ledger",
  LOCAL: "Local EVM",
};

const routeNames: Record<string, string> = {
  DEX_ONLY: "DEX only",
  DIRECT_MATCH: "Direct match",
  MULTI_ORDER_MATCH: "Multi-order match",
  HYBRID_MATCH: "Direct + DEX",
  PARTIAL_AND_KEEP: "Partial fill",
  VALID_DEX_ROUTE: "DEX fallback",
};

const labels: Record<string, string> = {
  COST_BOUND_UNKNOWN: "Cost bound unavailable",
  INSUFFICIENT_OPPOSITE_QUANTITY: "Insufficient opposing quantity",
  INSUFFICIENT_SAVING: "Below minimum net savings",
  DEX_PERMISSION: "DEX route outside signed permissions",
  ORDER_LIMIT: "Outside signed price or cost limits",
  NO_MATCH: "No eligible match",
  ZERO_QUOTE: "Quote unavailable",
  STALE_SNAPSHOT: "Market snapshot expired",
  FORK_CONFIRMED: "Reconciled",
  MOCK_CONFIRMED: "Ledger reconciled",
  CONFIRMATION: "Ledger confirmation",
  TRANSACTION_CONFIRMED: "Transaction confirmed",
  RECONCILIATION: "Receipt reconciliation",
  PENDING_CONFIRMATION: "Pending confirmation",
  TRANSACTION_FAILED: "Transaction rejected",
  ECONOMIC_VALIDATION: "Cost and savings checks",
  FINAL_STATE_CHECK: "Final preflight",
  FILTERING: "Order eligibility checks",
  OPTIMIZATION: "Route comparison",
  RPC_UNAVAILABLE: "Market connection unavailable",
  SIMULATION: "Settlement simulation",
  AI_CALL: "AI review",
  MODEL_NOT_CONFIGURED: "Model unavailable",
  MODEL_OR_TOOL_UNAVAILABLE: "Model or tool unavailable",
};

const label = (value: string) =>
  labels[value] ||
  value.charAt(0).toUpperCase() +
    value.slice(1).toLowerCase().replaceAll("_", " ");

const format = (raw: string, decimals: number) => {
  const [whole, fraction] = display(raw, decimals).split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return fraction ? grouped + "." + fraction : grouped;
};
const savings = (raw: string | null) =>
  raw === null ? "—" : format(raw, 6) + " USDT";
const time = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC",
  timeStyle: "medium",
});

function RouteComparison({ quote }: { quote: ActivityQuote }) {
  return (
    <>
      <div className="execution-summary">
        <div>
          <span>Selected route</span>
          <strong>
            {quote.selected
              ? (routeNames[quote.selected.kind] ?? label(quote.selected.kind))
              : "No eligible route"}
          </strong>
        </div>
        <div>
          <span>Combined net savings</span>
          <strong>
            {savings(quote.selected?.netSavingsMicroUSDT ?? null)}
          </strong>
        </div>
        <div>
          <span>Reference block</span>
          <strong>{format(quote.blockNumber, 0)}</strong>
        </div>
      </div>
      <p className="execution-note">
        {quote.combinationsChecked.toLocaleString("en-US")} combinations checked
        {quote.truncated && " · search limit reached"}. Net savings are
        estimates after cost bounds.
      </p>
      {quote.candidates.length > 0 && (
        <div className="execution-table">
          <table aria-label="Route candidates">
            <thead>
              <tr>
                <th scope="col">Route</th>
                <th scope="col">Direct (WHSK)</th>
                <th scope="col">DEX (WHSK)</th>
                <th scope="col">Net savings</th>
                <th scope="col">Eligibility</th>
              </tr>
            </thead>
            <tbody>
              {quote.candidates.map((route, index) => (
                <tr
                  key={index}
                  data-selected={Boolean(quote.selected && index === 0)}
                >
                  <th scope="row">
                    {routeNames[route.kind] ?? label(route.kind)}
                  </th>
                  <td>
                    {format(
                      (
                        BigInt(route.fixedFilled) - BigInt(route.dexFixed)
                      ).toString(),
                      18,
                    )}
                  </td>
                  <td>{format(route.dexFixed, 18)}</td>
                  <td>{savings(route.netSavingsMicroUSDT)}</td>
                  <td>
                    {quote.selected && index === 0
                      ? "Selected"
                      : route.eligible
                        ? "Eligible"
                        : route.reason
                          ? label(route.reason)
                          : "Ineligible"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {quote.candidateCount > quote.candidates.length && (
        <p className="execution-note">
          Showing {quote.candidates.length} of {quote.candidateCount}{" "}
          candidates.
        </p>
      )}
    </>
  );
}

function EventLine({ event }: { event: ActivityEvent }) {
  const { data } = event;
  const context = data.quoteId
    ? `Quote ${data.quoteId}`
    : data.executionId
      ? `Settlement ${data.executionId}`
      : data.orders == null
        ? ""
        : `${data.orders} orders`;
  return (
    <li>
      <time dateTime={new Date(event.at * 1000).toISOString()}>
        {time.format(event.at * 1000)} UTC
      </time>
      <span>{label(event.kind)}</span>
      {event.kind === "AI_CALL" ? (
        <span>
          {data.plannerError
            ? label(data.plannerError)
            : `${data.llmCalls ?? 0} model calls · ${data.tokens ?? 0} tokens · ${data.latencyMs ?? 0} ms`}
        </span>
      ) : (
        context && <span>{context}</span>
      )}
    </li>
  );
}

export function ExecutionActivity({
  orderId,
  preview,
}: {
  orderId?: string;
  preview?: ActivityQuote | null;
}) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [quoteId, setQuoteId] = useState("");
  const [disconnected, setDisconnected] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let refresh: ReturnType<typeof setTimeout>;
    setSnapshot(null);
    setQuoteId("");
    setDisconnected(false);
    async function poll() {
      try {
        const signal = AbortSignal.any([
          controller.signal,
          AbortSignal.timeout(5000),
        ]);
        const query = orderId ? "?" + new URLSearchParams({ orderId }) : "";
        const data = await api<Snapshot>(
          "/agent/activity" + query,
          undefined,
          signal,
        );
        if (!controller.signal.aborted) {
          setSnapshot(data);
          setDisconnected(false);
        }
      } catch {
        if (!controller.signal.aborted) setDisconnected(true);
      }
      if (!controller.signal.aborted) refresh = setTimeout(poll, 2000);
    }
    void poll();
    return () => {
      controller.abort();
      clearTimeout(refresh);
    };
  }, [orderId]);

  const quotes = preview
    ? [preview, ...(snapshot?.quotes ?? [])]
    : (snapshot?.quotes ?? []);
  const selectedQuote =
    quotes.find((q) => String(q.id) === quoteId) ?? quotes[0];
  return (
    <section className="execution-activity" aria-label="Execution activity">
      <header className="execution-heading">
        <h1>Execution activity</h1>
        {snapshot && (
          <span>
            {networkNames[snapshot.network] || snapshot.network}
            {snapshot.chainId && ` · Chain ${snapshot.chainId}`}
            {snapshot.action === "READ_ONLY" && " · Read only"}
          </span>
        )}
      </header>
      {disconnected && (
        <p className="execution-notice" role="status">
          Execution feed{" "}
          {snapshot
            ? "disconnected. Showing last update."
            : "unavailable. Reconnecting…"}
        </p>
      )}
      {snapshot && !snapshot.healthy && (
        <p className="execution-notice" role="status">
          Market connection degraded.
        </p>
      )}
      {!snapshot && !disconnected && (
        <p role="status">Connecting to the execution engine…</p>
      )}
      {snapshot && (
        <>
          <section className="execution-card">
            <div className="execution-card-heading">
              <h2>Route comparison</h2>
              {quotes.length > 0 && (
                <label>
                  Quote
                  <select
                    value={selectedQuote?.id ?? ""}
                    onChange={(e) => setQuoteId(e.target.value)}
                  >
                    {quotes.map((quote) => (
                      <option key={quote.id} value={quote.id}>
                        {quote.id === 0 ? "Current quote" : `#${quote.id}`} ·{" "}
                        {format(quote.blockNumber, 0)}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
            {selectedQuote ? (
              <>
                {selectedQuote.id === 0 && (
                  <p className="execution-note">
                    Indicative quote · Settlement requires a signed order.
                  </p>
                )}
                <RouteComparison quote={selectedQuote} />
              </>
            ) : (
              <p>No route searches recorded.</p>
            )}
          </section>
          <div className="execution-columns">
            <section className="execution-card">
              <h2>Recent settlements</h2>
              {snapshot.settlements.length === 0 && (
                <p>No settlement records.</p>
              )}
              <ul className="execution-settlements">
                {snapshot.settlements.map((item) => (
                  <li key={item.id}>
                    <div>
                      <strong>
                        {routeNames[item.route.kind] ?? label(item.route.kind)}
                      </strong>
                      <span>{label(item.status)}</span>
                    </div>
                    <p>
                      {format(item.route.fixedFilled, 18)} WHSK ·{" "}
                      {snapshot.quotes.some((q) => q.id === item.quoteId) ? (
                        <button
                          className="execution-quote-link"
                          onClick={() => setQuoteId(String(item.quoteId))}
                        >
                          Quote {item.quoteId}
                        </button>
                      ) : (
                        `Quote ${item.quoteId}`
                      )}
                    </p>
                    {item.transactionHash && (
                      <code>{item.transactionHash}</code>
                    )}
                    {item.transactionHash && item.gasUnits && (
                      <p>{format(item.gasUnits, 0)} gas used</p>
                    )}
                  </li>
                ))}
              </ul>
            </section>
            <section className="execution-card">
              <h2>Engine events</h2>
              {selectedQuote?.id === 0 && (
                <dl className="quote-evaluation" aria-label="Quote evaluation">
                  <dt>Market snapshot</dt>
                  <dd>Block {format(selectedQuote.blockNumber, 0)}</dd>
                  <dt>Route comparison</dt>
                  <dd>{selectedQuote.candidateCount} candidates evaluated</dd>
                  <dt>Decision</dt>
                  <dd>
                    {selectedQuote.selected
                      ? (routeNames[selectedQuote.selected.kind] ??
                        label(selectedQuote.selected.kind))
                      : "No eligible route under these terms"}
                  </dd>
                </dl>
              )}
              {snapshot.events.length === 0 && selectedQuote?.id !== 0 && (
                <p>No engine events recorded.</p>
              )}
              <ol className="execution-events">
                {snapshot.events.map((event) => (
                  <EventLine key={event.id} event={event} />
                ))}
              </ol>
            </section>
          </div>
          <section
            className="execution-card execution-review"
            aria-label="AI order review"
          >
            <AgentQuery />
          </section>
        </>
      )}
    </section>
  );
}
