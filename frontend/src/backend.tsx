import { useEffect, useState } from "react";
import type { Address, Hex } from "viem";
import { api, signLocal, type LocalOrder } from "./engine";
import { AgentQuery } from "./AgentQuery";
import { LocalOrderForm } from "./LocalOrder";
import { display } from "./network";
import { message } from "./wallet";
import { Tag } from "./evidence";
type OrderView = {
  orderId: Hex;
  order: LocalOrder;
  remaining: string;
  status: string;
};
type Event = {
  id: number;
  at: number;
  kind: string;
  payload: {
    orderId?: string;
    quoteId?: string;
    reason?: string;
    executionId?: string;
  };
};
type Receipt = {
  mode: string;
  evidence: string;
  transactionHash: string | null;
  gasUnits: string;
  walletDeltas: {
    maker: string;
    token: string;
    change: string;
    debited: string;
  }[];
  participants: {
    orderId: string;
    fixed?: string;
    spent?: string;
    received?: string;
    feeUSDT?: string;
    cumulativeWHSK?: string;
    benchmarkUSDT?: string;
  }[];
};
type Execution = { id: number; status: string; receipt: Receipt | null };
type Info = { mode: string; broadcastEnabled: boolean; lastError?: string };
interface Candidate {
  totalConservativeSavingUSDT?: string | null;
  kind: string;
  fixedFilled: string;
  remaining: string;
  dexFixed: string;
  eligible: boolean;
  reason: string | null;
  savings: {
    orderId: string;
    conservativeSaving: string;
    gross: string;
    dexGross: string;
    costs: Record<string, string>;
  }[];
}
type Comparison = {
  comparison: {
    evidence: string;
    blockHash: string;
    blockNumber: string;
    truncated: boolean;
    candidates: Candidate[];
    selected: Candidate | null;
  };
};
const short = (s: string) => s.slice(0, 8) + "…" + s.slice(-4);
function Candidates({ result }: { result: Comparison }) {
  const r = result.comparison;
  return (
    <div>
      <h3>Candidates · {r.evidence}</h3>
      <p>
        Reference block {r.blockNumber} · {short(r.blockHash)} · Search result{" "}
        {r.selected?.kind || "Unselected"}
        {r.truncated ? " · Search limit reached" : ""}
      </p>
      {r.candidates.map((c, i) => (
        <details key={i}>
          <summary>
            {c.kind} · {display(c.fixedFilled, 18)} WHSK ·{" "}
            {c.eligible ? "Eligible" : c.reason}
            {c.eligible &&
              c.totalConservativeSavingUSDT != null &&
              ` · total net savings ${display(c.totalConservativeSavingUSDT)} USDT`}
          </summary>
          <p>
            Direct{" "}
            {display(
              (BigInt(c.fixedFilled) - BigInt(c.dexFixed)).toString(),
              18,
            )}{" "}
            / DEX {display(c.dexFixed, 18)} / remainder {display(c.remaining, 18)}{" "}
            WHSK
          </p>
          {c.savings.map((s) => (
            <div key={s.orderId}>
              <code>{s.orderId}</code>
              <p>
                Reference {display(s.dexGross)} · route {display(s.gross)} · conservative net savings {display(s.conservativeSaving)} USDT
              </p>
              <p>
                {Object.entries(s.costs)
                  .map(([k, v]) => k + " " + display(v))
                  .join(" / ")}{" "}
                USDT
              </p>
            </div>
          ))}
        </details>
      ))}
    </div>
  );
}
export function BackendView({
  section,
  account,
  chain,
}: {
  section: string;
  account: Address | null;
  chain: number | null;
}) {
  const [info, setInfo] = useState<Info | null>(null),
    [orders, setOrders] = useState<OrderView[]>([]),
    [events, setEvents] = useState<Event[]>([]),
    [execs, setExecs] = useState<Execution[]>([]);
  const [problem, setProblem] = useState(""),
    [readError, setReadError] = useState(""),
    [comp, setComp] = useState<Comparison | null>(null),
    [revision, refresh] = useState(0);
  useEffect(() => {
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let stream: EventSource | undefined;
    async function read() {
      try {
        const status = await api<Info>(
          "/agent/status",
          undefined,
          abort.signal,
        );
        if (abort.signal.aborted) return;
        setInfo(status);
        if (section === "Orderbook")
          setOrders(await api<OrderView[]>("/orders", undefined, abort.signal));
        if (section === "Execution History")
          setExecs(
            await api<Execution[]>("/executions", undefined, abort.signal),
          );
        if (section === "Agent Activity" && !stream) {
          stream = new EventSource("/engine/agent/events/stream");
          stream.onopen = () => setReadError("");
          stream.onmessage = (m) => {
            try {
              const row: Event = JSON.parse(m.data);
              setEvents((prev) =>
                prev.some((e) => e.id === row.id)
                  ? prev
                  : [row, ...prev].sort((a, b) => b.id - a.id).slice(0, 150),
              );
            } catch {
              setReadError("Invalid event format");
            }
          };
          stream.onerror = () =>
            setReadError("Event stream disconnected. Reconnecting…");
        }
        if (section !== "Agent Activity") setReadError("");
      } catch (e) {
        if (!abort.signal.aborted) {
          setInfo(null);
          setReadError(message(e));
        }
      }
      if (!abort.signal.aborted) timer = setTimeout(read, 4000);
    }
    void read();
    return () => {
      abort.abort();
      clearTimeout(timer);
      stream?.close();
    };
  }, [section, revision]);
  async function action(f: () => Promise<void>) {
    setProblem("");
    try {
      await f();
    } catch (e) {
      setProblem(message(e));
    }
  }
  const comparison = (path: string, body?: unknown) =>
    action(async () => setComp(await api<Comparison>(path, body)));
  if (section === "Local Order")
    return (
      <LocalOrderForm
        key={String(account) + chain}
        account={account}
        chain={chain}
      />
    );
  return (
    <section className="panel">
      <div className="section-head">
        <h2>{section}</h2>
        <Tag>
          {info?.mode === "MOCK"
            ? "SYNTHETIC · MOCK"
            : info?.mode || "UNVERIFIED"}
        </Tag>
      </div>
      {readError && (
        <p role="alert" className="error">
          {readError}
        </p>
      )}
      {info?.lastError && <p className="error">{info.lastError}</p>}
      {section === "Orderbook" && (
        <>
          <p>
            Off-chain cancellation closes the order in the book. On-chain invalidation requires a separate contract call.
          </p>
          <div className="tablewrap">
            <table>
              <thead>
                <tr>
                  {[
                    "Order ID",
                    "Side",
                    "Original WHSK",
                    "Filled",
                    "Remaining WHSK",
                    "USDT limit",
                    "Expiry (UTC)",
                    "Status",
                    "Actions",
                  ].map((h) => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {orders.map((r) => (
                  <tr key={r.orderId}>
                    <td title={r.orderId}>{short(r.orderId)}</td>
                    <td>{r.order.kind === "EXACT_IN" ? "Sell" : "Buy"}</td>
                    <td>{display(r.order.fixedAmount, 18)}</td>
                    <td>
                      {display(
                        (
                          BigInt(r.order.fixedAmount) - BigInt(r.remaining)
                        ).toString(),
                        18,
                      )}
                    </td>
                    <td>{display(r.remaining, 18)}</td>
                    <td>{display(r.order.limitAmount)}</td>
                    <td>
                      {new Date(Number(r.order.expiry) * 1000).toISOString()}
                    </td>
                    <td>{r.status}</td>
                    <td>
                      {r.status === "OPEN" && (
                        <>
                          <button
                            onClick={() =>
                              void comparison("/quotes", { orderId: r.orderId })
                            }
                          >
                            Compare candidates
                          </button>
                          {account?.toLowerCase() ===
                            r.order.maker.toLowerCase() && (
                            <button
                              disabled={
                                chain !== 31337 ||
                                !["MOCK", "FORK"].includes(info?.mode || "")
                              }
                              onClick={() =>
                                void action(async () => {
                                  const { signature } = await signLocal(
                                    account!,
                                    r.orderId,
                                  );
                                  await api(
                                    "/orders/" + r.orderId + "/cancel",
                                    { signature },
                                  );
                                  refresh((n) => n + 1);
                                })
                              }
                            >
                              Cancel off-chain
                            </button>
                          )}
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {info && !orders.length && <p>No orders registered.</p>}
        </>
      )}
      {section === "Agent Activity" && (
        <>
          <AgentQuery />
          {!events.length && info && <p>Waiting for events</p>}
          {events.map((e) => (
            <div className="event" key={e.id}>
              <code>
                #{e.id} · {new Date(e.at * 1000).toISOString()}
              </code>
              <h3>{e.kind}</h3>
              {e.payload.orderId && <code>{e.payload.orderId}</code>}{" "}
              {e.payload.reason}{" "}
              {e.payload.quoteId && (
                <button
                  onClick={() =>
                    void comparison("/quotes/" + e.payload.quoteId)
                  }
                >
                  Candidate #{e.payload.quoteId}
                </button>
              )}
            </div>
          ))}
        </>
      )}
      {section === "Execution History" && (
        <>
          {info && !execs.length && <p>No executions recorded.</p>}
          {execs.map((e) => (
            <div className="review" key={e.id}>
              <h3>
                #{e.id} · {e.status}
              </h3>
              {e.receipt && (
                <>
                  <Tag>{e.receipt.evidence}</Tag>
                  <p>
                    {e.receipt.mode === "FORK"
                      ? "Fork receipt gas used"
                      : "Simulated gas units"}{" "}
                    {e.receipt.gasUnits} · Actual L1/L2 fees, approval costs and realized savings unmeasured
                  </p>
                  <p>Transaction hash {e.receipt.transactionHash || "None"}</p>
                  {e.receipt.mode === "FORK" &&
                    e.receipt.participants.map((p) => (
                      <p key={p.orderId}>
                        Order {short(p.orderId)} · spent {p.spent} / received{" "}
                        {p.received} (raw token units) · filled{" "}
                        {display(p.cumulativeWHSK || "0", 18)} WHSK · fee{" "}
                        {display(p.feeUSDT ?? null)} USDT
                      </p>
                    ))}
                  {e.receipt.walletDeltas.map((w, i) => (
                    <p key={i}>
                      {short(w.maker)} ·{" "}
                      {w.token.toLowerCase().startsWith("0xb210")
                        ? display(w.change, 18) + " WHSK"
                        : display(w.change) + " USDT"}
                    </p>
                  ))}
                </>
              )}
              <button
                onClick={() =>
                  void comparison("/executions/" + e.id + "/comparison")
                }
              >
                Participant costs and routes
              </button>
            </div>
          ))}
        </>
      )}
      {problem && (
        <p role="alert" className="error">
          {problem}
        </p>
      )}
      {comp && <Candidates result={comp} />}
    </section>
  );
}
