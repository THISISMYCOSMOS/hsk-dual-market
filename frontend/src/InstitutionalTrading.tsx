import { OrderChat } from "./OrderChat";
import { useEffect, useRef, useState, type ReactNode } from "react";
import "./institution.css";

type Session = { owner: string; role: string; token: string };
type Leg = {
  asset: string;
  lots: number;
  cashDelta: number;
  fee: number;
  cost: number;
  improvement: number;
  account: string;
  tradeId?: string;
};
type Ticket = {
  asset: string;
  side: string;
  lots: number;
  limitMicroUSDTPerLot: number;
  maxCost: number;
  maxFee: number;
  minimumImprovement: number;
  minimumRemainingLots: number;
  partial: boolean;
  approvedPeers: string[];
  expiry: number;
  account: string;
};
type Order = {
  order: Ticket;
  remaining: number;
  fills: Leg[];
  status?: "PENDING" | "FILLED" | "EXPIRED";
};
type Preview = {
  status: string;
  own?: Leg;
  expires?: number;
  planHash?: string;
};
type OrderSummary = {
  orderId: string;
  asset: string;
  side: string;
  remaining: number;
};
type Goal = { status: string; shortfallMicroUSDT: number; steps: Leg[] };
type Review = {
  decision: string;
  llmCalls: number;
  plannerError?: string;
  tools: { name: string; status: string }[];
};
const message = (e: unknown) =>
  e instanceof Error && !/[가-힣]/.test(e.message)
    ? e.message
    : "The request could not be completed.";
const time = (s: number) =>
  new Date(s * 1000).toLocaleString("en-US", {
    timeZone: "UTC",
    timeZoneName: "short",
  });
const money = (v: number) => {
  if (!Number.isSafeInteger(v)) return "Outside display precision";
  const amount = BigInt(v);
  const magnitude = amount < 0n ? -amount : amount;
  const whole = (magnitude / 1000000n).toLocaleString("en-US");
  const fraction = (magnitude % 1000000n)
    .toString()
    .padStart(6, "0")
    .replace(/0+$/, "")
    .padEnd(2, "0");
  return (amount < 0n ? "−" : "") + whole + "." + fraction + " USDT";
};
const lots = (value: number) => value.toLocaleString("en-US");
const cashDirection = (v: number) => (v < 0 ? "Net payment" : "Net proceeds");
const micros = (value: string) => {
  if (!/^\d+(\.\d{1,6})?$/.test(value))
    throw Error("Enter a USDT amount with up to six decimals.");
  const [whole, fraction = ""] = value.split(".");
  const raw = Number(
    BigInt(whole) * 1000000n + BigInt(fraction.padEnd(6, "0")),
  );
  if (!Number.isSafeInteger(raw))
    throw Error("Amount exceeds supported precision.");
  return raw;
};
function localTimestamp(value: string, fieldName: string) {
  const normalized = value.trim().replace(" ", "T");
  const parts = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(normalized);
  const date = new Date(normalized);
  const entered = parts?.slice(1).map(Number);
  const parsed = [
    date.getFullYear(),
    date.getMonth() + 1,
    date.getDate(),
    date.getHours(),
    date.getMinutes(),
  ];
  if (!entered || !entered.every((part, index) => part === parsed[index])) {
    throw Error("Enter a valid " + fieldName + " in YYYY-MM-DD HH:MM format.");
  }
  return Math.floor(date.getTime() / 1000);
}

const orderPath = (id: string) => {
  if (!/^0x[\da-f]{64}$/i.test(id)) throw Error("Enter the 32-byte order ID.");
  return "/orders/" + id;
};

async function readSessionFile(file: File) {
  try {
    if (file.size > 8192) throw Error();
    const data: unknown = JSON.parse(await file.text());
    if (
      !data ||
      typeof data !== "object" ||
      !("accessToken" in data) ||
      typeof data.accessToken !== "string" ||
      !data.accessToken.trim()
    )
      throw Error();
    const orderId = "orderId" in data ? data.orderId : undefined;
    if (orderId !== undefined && typeof orderId !== "string") throw Error();
    if (orderId) orderPath(orderId);
    return { accessToken: data.accessToken, orderId };
  } catch {
    throw Error("Invalid session file.");
  }
}

async function request<T>(
  token: string,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const r = await fetch("/institution-api" + path, {
    method: body === undefined ? "GET" : "POST",
    cache: "no-store",
    credentials: "omit",
    redirect: "error",
    headers: {
      Authorization: "Bearer " + token,
      "Content-Type": "application/json",
    },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  if (!r.ok || !r.headers.get("content-type")?.includes("application/json")) {
    const errors: Record<number, string> = {
      401: "Session rejected. Check your access token.",
      403: "Your role does not permit this action.",
      404: "Order or service unavailable for this session.",
      409: "Request rejected. Refresh the order and review the latest terms.",
      422: "Check the order fields and expiry.",
    };
    throw Error(errors[r.status] || "The institution service is unavailable.");
  }
  return r.json();
}

function CashSummary({ leg }: { leg: Leg }) {
  return (
    <>
      <div className="inst-metric">
        <span>{cashDirection(leg.cashDelta)}</span>
        <strong>{money(Math.abs(leg.cashDelta))}</strong>
      </div>
      <dl className="inst-facts">
        <dt>Fill quantity</dt>
        <dd>
          {lots(leg.lots)} {leg.asset} lots
        </dd>
        <dt>Total cost</dt>
        <dd>{money(leg.cost)}</dd>
        <dt>Service fee</dt>
        <dd>{money(leg.fee)}</dd>
        <dt>Improvement vs order limit</dt>
        <dd className={leg.improvement > 0 ? "positive" : undefined}>
          {money(leg.improvement)}
        </dd>
        <dt>Settlement account</dt>
        <dd className="inst-id">{leg.account}</dd>
      </dl>
    </>
  );
}

export function InstitutionalTrading({
  children,
  showAccount = true,
}: {
  children: ReactNode;
  showAccount?: boolean;
}) {
  const [session, setSession] = useState<Session | null>(null);
  const [entry, setEntry] = useState("");
  const [showConnect, setShowConnect] = useState(false);
  const [showToken, setShowToken] = useState(false);
  const [tab, setTab] = useState("Orders"),
    [id, setId] = useState(""),
    [order, setOrder] = useState<Order | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null),
    [goal, setGoal] = useState<Goal | null>(null),
    [ai, setAi] = useState<Review | null>(null);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [note, setNote] = useState(""),
    [now, setNow] = useState(Date.now());
  const [target, setTarget] = useState(""),
    [deadline, setDeadline] = useState("");
  let chatDeadline: number | undefined;
  try { chatDeadline = localTimestamp(deadline, "deadline"); } catch { /* The funding form accepts only a valid deadline. */ }
  const [history, setHistory] = useState<OrderSummary[]>([]);
  const [historyUnavailable, setHistoryUnavailable] = useState(false);
  const activeOperation = useRef(false);
  useEffect(() => {
    if (!showAccount || !session) return;
    const requestAbort = new AbortController();
    request<OrderSummary[]>(
      session.token,
      "/orders",
      undefined,
      requestAbort.signal,
    )
      .then((rows) => {
        if (requestAbort.signal.aborted) return;
        setHistory(rows);
        setHistoryUnavailable(false);
      })
      .catch(() => {
        if (!requestAbort.signal.aborted) setHistoryUnavailable(true);
      });
    return () => requestAbort.abort();
  }, [session, order, showAccount]);
  const trader = session?.role === "trader";
  const awaitingMatch = order?.status === "PENDING";
  useEffect(() => {
    if (!showAccount || !session || !awaitingMatch) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      try {
        const updated = await request<Order>(session.token, orderPath(id), undefined, controller.signal);
        if (controller.signal.aborted) return;
        setOrder((current) => current && current.status === updated.status && current.remaining === updated.remaining ? current : updated);
        if (updated.status !== "PENDING") setPreview(null);
      } catch {
        // Keep the last confirmed order state while retrying.
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(refresh, 1000);
      }
    };
    timer = setTimeout(refresh, 1000);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [awaitingMatch, id, session, showAccount]);
  useEffect(() => {
    if (!showAccount || !preview?.expires) return;
    const handle = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(handle);
  }, [preview, showAccount]);
  const ttl = Math.max(0, Math.ceil((preview?.expires ?? 0) - now / 1000));
  const precise =
    preview?.own &&
    [
      preview.own.cashDelta,
      preview.own.fee,
      preview.own.cost,
      preview.own.improvement,
    ].every(Number.isSafeInteger);
  async function run(action: () => Promise<void>) {
    if (activeOperation.current) return;
    activeOperation.current = true;
    setBusy(true);
    setError("");
    setNote("");
    try {
      await action();
    } catch (e) {
      setError(message(e));
    } finally {
      activeOperation.current = false;
      setBusy(false);
    }
  }
  async function connect(rawCredential: string, orderId = "") {
    const token = rawCredential.trim();
    if (!token) throw Error("Enter your institution access token.");
    const account = await request<Omit<Session, "token">>(token, "/session");
    setSession({ ...account, token });
    setEntry("");
    setShowConnect(false);
    setShowToken(false);
    if (orderId) {
      setId(orderId);
      setOrder(await request<Order>(token, orderPath(orderId)));
    }
  }

  function disconnect() {
    setSession(null);
    setId("");
    setOrder(null);
    setPreview(null);
    setHistory([]);
    setHistoryUnavailable(false);
    setTarget("");
    setDeadline("");
    setGoal(null);
    setAi(null);
    setNote("");
    setError("");
    setTab("Orders");
  }

  function forAccount<T>(path: string, body?: unknown) {
    if (!session) throw Error("Connect an institution account first.");
    return request<T>(session.token, path, body);
  }

  async function funding(review: boolean) {
    const body = {
      targetMicroUSDT: micros(target),
      deadline: localTimestamp(deadline, "deadline"),
    };
    if (!Number.isFinite(body.deadline) || body.deadline <= Date.now() / 1000)
      throw Error("Choose a future deadline.");
    if (review) setAi(await forAccount<Review>("/agent/goal", body));
    else setGoal(await forAccount<Goal>("/goals/preview", body));
  }
  return (
    <section className="inst-desk" aria-label="Institutional trading">
      {showAccount && (
        <div className="inst-account">
          <div className="inst-account-state">
            <strong>Institution account</strong>
            {session ? (
              <>
                <code className="inst-id">{session.owner}</code>
                <span>
                  {trader ? "Trading enabled" : "Read only"} · Local ledger
                </span>
              </>
            ) : (
              <span>Disconnected</span>
            )}
          </div>
          {session ? (
            <button type="button" disabled={busy} onClick={disconnect}>
              Disconnect
            </button>
          ) : (
            <div className="inst-account-actions">
              <button
                type="button"
                aria-expanded={showConnect}
                disabled={busy}
                onClick={() => {
                  setShowConnect((visible) => !visible);
                  setShowToken(false);
                }}
              >
                Connect account
              </button>
              <label className="inst-file">
                Import session
                <input
                  aria-label="Import session"
                  type="file"
                  accept=".json,application/json"
                  disabled={busy}
                  onChange={(e) => {
                    const file = e.currentTarget.files?.[0];
                    e.currentTarget.value = "";
                    if (!file) return;
                    void run(async () => {
                      const { accessToken, orderId } =
                        await readSessionFile(file);
                      await connect(accessToken, orderId);
                    });
                  }}
                />
              </label>
            </div>
          )}
          {!session && showConnect && (
            <form
              className="inst-connect"
              onSubmit={(e) => {
                e.preventDefault();
                void run(() => connect(entry));
              }}
            >
              <label>
                Access token
                <input
                  type={showToken ? "text" : "password"}
                  autoComplete="off"
                  spellCheck={false}
                  disabled={busy}
                  required
                  value={entry}
                  onChange={(e) => setEntry(e.target.value)}
                />
              </label>
              <button
                type="button"
                aria-pressed={showToken}
                disabled={busy}
                onClick={() => setShowToken((visible) => !visible)}
              >
                {showToken ? "Hide token" : "Show token"}
              </button>
              <button disabled={busy}>
                {busy ? "Connecting…" : "Connect session"}
              </button>
            </form>
          )}
          {!session && error && (
            <p className="inst-account-alert" role="alert">
              {error}
            </p>
          )}
        </div>
      )}
      {children}

      {showAccount && session && (
        <section
          className="inst-management"
          aria-label="Institution account management"
        >
          <nav className="inst-tabs" aria-label="Institution operations">
            {["Orders", "Funding"].map((t) => (
              <button
                key={t}
                aria-pressed={tab === t}
                disabled={busy}
                onClick={() => {
                  setTab(t);
                  setAi(null);
                  setError("");
                  setNote("");
                }}
              >
                {t}
              </button>
            ))}
          </nav>
          <fieldset className="inst-body" disabled={busy}>
            {tab === "Orders" && (
              <div className="inst-columns">
                <section className="trade-card inst-card">
                  <h2>Account orders</h2>
                  {historyUnavailable && (
                    <p role="status">Recent orders unavailable.</p>
                  )}
                  {history.length > 0 && (
                    <label>
                      Recent orders
                      <select
                        aria-label="Recent orders"
                        value={history.some((r) => r.orderId === id) ? id : ""}
                        onChange={(e) => {
                          const selected = e.target.value;
                          if (!selected) return;
                          setId(selected);
                          setPreview(null);
                          setAi(null);
                          setOrder(null);
                          void run(async () =>
                            setOrder(
                              await forAccount<Order>(orderPath(selected)),
                            ),
                          );
                        }}
                      >
                        <option value="">Select an order</option>
                        {history.map((r) => (
                          <option key={r.orderId} value={r.orderId}>
                            {r.side === "SELL" ? "Sell" : "Buy"} {r.asset} ·{" "}
                            {lots(r.remaining)} lots open ·{" "}
                            {r.orderId.slice(0, 10)}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  <form
                    className="inst-order-lookup"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void run(async () => {
                        setPreview(null);
                        setOrder(null);
                        setAi(null);
                        setOrder(await forAccount<Order>(orderPath(id)));
                      });
                    }}
                  >
                    <label>
                      Order ID
                      <input
                        value={id}
                        required
                        onChange={(e) => {
                          setId(e.target.value.trim());
                          setOrder(null);
                          setPreview(null);
                          setAi(null);
                          setNote("");
                        }}
                      />
                    </label>
                    <button>Load order</button>
                  </form>
                  {order && (
                    <>
                      {order.status && (
                        <p role="status">
                          {{ PENDING: "Pending", FILLED: "Filled", EXPIRED: "Expired" }[order.status]}
                        </p>
                      )}
                      <div className="inst-metric">
                        <span>
                          {order.order.side === "BUY" ? "Buy" : "Sell"}{" "}
                          {order.order.asset} · Limit
                        </span>
                        <strong>
                          {money(order.order.limitMicroUSDTPerLot)}
                        </strong>
                        <span>per lot</span>
                      </div>
                      <div className="inst-order-actions">
                        <button
                          className="trade-action"
                          disabled={!order.remaining}
                          onClick={() =>
                            void run(async () => {
                              setPreview(null);
                              const v = await forAccount<Preview>(
                                orderPath(id) + "/preview",
                                {},
                              );
                              setNow(Date.now());
                              setPreview(v);
                            })
                          }
                        >
                          Preview settlement
                        </button>
                        <button
                          onClick={() =>
                            void run(async () =>
                              setAi(
                                await forAccount<Review>("/agent/review", {
                                  orderId: id,
                                  intent: "review",
                                }),
                              ),
                            )
                          }
                        >
                          Review with AI
                        </button>
                        <OrderChat title="Private order assistant" context="institution" current={{}} orderId={id}
                          request={(data, signal) => request(session.token, "/agent/order-chat", data, signal)}
                          monitor={(data, signal) => request(session.token, "/agent/order-monitor", data, signal)} />
                      </div>
                      <dl className="inst-facts">
                        <dt>Original / remaining</dt>
                        <dd>
                          {order.order.lots.toLocaleString("en-US")} /{" "}
                          {order.remaining.toLocaleString("en-US")} lots
                        </dd>
                        <dt>Order expiry</dt>
                        <dd>{time(order.order.expiry)}</dd>
                        <dt>Settlement account</dt>
                        <dd className="inst-id">{order.order.account}</dd>
                        <dt>Maximum total cost</dt>
                        <dd>{money(order.order.maxCost)}</dd>
                        <dt>Maximum service fee</dt>
                        <dd>{money(order.order.maxFee)}</dd>
                        <dt>Minimum improvement</dt>
                        <dd>{money(order.order.minimumImprovement)}</dd>
                        <dt>Minimum retained lots</dt>
                        <dd>
                          {order.order.minimumRemainingLots.toLocaleString(
                            "en-US",
                          )}
                        </dd>
                        <dt>Partial fills</dt>
                        <dd>
                          {order.order.partial ? "Allowed" : "All or none"}
                        </dd>
                        <dt>Approved peers</dt>
                        <dd className="inst-id">
                          {order.order.approvedPeers.map((peer) => (
                            <div key={peer}>{peer}</div>
                          ))}
                        </dd>
                      </dl>
                    </>
                  )}
                </section>
                <section className="result-card inst-card">
                  <h2>Settlement review</h2>
                  {preview?.own ? (
                    <>
                      <CashSummary leg={preview.own} />
                      <p role="status">
                        {ttl
                          ? "Approval expires in " + ttl + "s"
                          : "Quote expired. Request a new preview."}
                      </p>
                      {!precise && (
                        <p role="alert">
                          The settlement exceeds the precision supported by this
                          desk.
                        </p>
                      )}
                      {trader && (
                        <button
                          className="trade-action"
                          disabled={!ttl || !precise || !preview.planHash}
                          onClick={() =>
                            void run(async () => {
                              const permission = preview;
                              setPreview(null);
                              if (
                                !permission.expires ||
                                permission.expires * 1000 <= Date.now()
                              ) {
                                throw Error(
                                  "Quote expired. Request a new preview.",
                                );
                              }
                              const r = await forAccount<Preview>(
                                orderPath(id) + "/settle",
                                {
                                  planHash: permission.planHash,
                                  expires: permission.expires,
                                },
                              );
                              setNote(
                                r.status === "MOCK_SETTLED"
                                  ? "Mock-ledger settlement recorded locally. No on-chain transaction was made."
                                  : "No eligible plan.",
                              );
                              setOrder(null);
                              setOrder(await forAccount<Order>(orderPath(id)));
                            })
                          }
                        >
                          Confirm settlement
                        </button>
                      )}
                    </>
                  ) : (
                    <p>
                      {preview
                        ? "No eligible match meets the signed terms."
                        : order?.fills.length
                          ? "Fills below are local mock-ledger records."
                          : "Preview an open order to review its fill and fees."}
                    </p>
                  )}
                  {order?.fills.map((leg) => (
                    <div key={leg.tradeId} className="inst-fill">
                      <h3>Fill receipt</h3>
                      <p role="note">
                        Local mock ledger. This is not an on-chain record.
                      </p>
                      <p className="inst-id">Trade {leg.tradeId}</p>
                      <CashSummary leg={leg} />
                    </div>
                  ))}
                </section>
              </div>
            )}
            {tab === "Funding" && (
              <div className="inst-columns">
                <form
                  className="trade-card inst-card"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void run(() => funding(false));
                  }}
                >
                  <h2>Funding target</h2>
                  <OrderChat title="Funding assistant" context="institution" current={{}}
                    goalTarget={/^\d{1,18}(?:\.\d{1,6})?$/.test(target) ? target : undefined}
                    goalDeadline={chatDeadline}
                    request={(data, signal) => request(session.token, "/agent/order-chat", data, signal)} />
                  <label>
                    Target cash balance (USDT)
                    <input
                      required
                      inputMode="decimal"
                      value={target}
                      onChange={(e) => {
                        setTarget(e.target.value);
                        setGoal(null);
                        setAi(null);
                      }}
                    />
                  </label>
                  <label>
                    Deadline (local time)
                    <input
                      type="text"
                      placeholder="YYYY-MM-DD HH:MM"
                      autoComplete="off"
                      required
                      value={deadline}
                      onChange={(e) => {
                        setDeadline(e.target.value);
                        setGoal(null);
                        setAi(null);
                      }}
                    />
                  </label>
                  <button className="trade-action">
                    Calculate funding plan
                  </button>
                  <button
                    type="button"
                    onClick={() => void run(() => funding(true))}
                  >
                    Review goal with AI
                  </button>
                </form>
                <section className="result-card inst-card">
                  <h2>Funding projection</h2>
                  {goal ? (
                    <>
                      <h3>
                        {goal.status === "FEASIBLE"
                          ? "Target achievable"
                          : "Funding shortfall"}
                      </h3>
                      <div className="inst-metric">
                        <span>Shortfall</span>
                        <strong>{money(goal.shortfallMicroUSDT)}</strong>
                      </div>
                      {goal.steps.map((leg, i) => (
                        <div className="inst-fill" key={i}>
                          <CashSummary leg={leg} />
                        </div>
                      ))}
                    </>
                  ) : (
                    <p>Set a target to project cash from eligible orders.</p>
                  )}
                </section>
              </div>
            )}
          </fieldset>
          {busy && <p role="status">Processing request…</p>}
          {note && <p role="status">{note}</p>}
          {error && <p role="alert">{error}</p>}
          {ai && (
            <section className="inst-agent">
              <h2>Agent review</h2>
              <p>
                {ai.plannerError === "MODEL_NOT_CONFIGURED"
                  ? "Model unavailable"
                  : ai.plannerError || ai.decision.replaceAll("_", " ")}{" "}
                · Model calls {ai.llmCalls}
              </p>
              {ai.tools.map((t, i) => (
                <p key={i}>
                  {t.name.replaceAll("_", " ")} · {t.status}
                </p>
              ))}
            </section>
          )}
        </section>
      )}
    </section>
  );
}
