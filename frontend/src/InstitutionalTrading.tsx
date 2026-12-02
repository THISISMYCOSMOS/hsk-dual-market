import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { getAddress, isHex, keccak256, stringToHex } from "viem";
import "./institution.css";

type Session = { owner: string; role: string; scope: string; token: string };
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
type Order = { order: Ticket; remaining: number; fills: Leg[] };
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
const money = (v: number | bigint) => {
  if (typeof v === "number" && !Number.isSafeInteger(v))
    return "Outside display precision";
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
const randomHash = () =>
  "0x" +
  Array.from(crypto.getRandomValues(new Uint8Array(32)), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
const field = (form: FormData, k: string) => String(form.get(k) ?? "").trim();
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
async function request<T>(
  token: string,
  path: string,
  body?: unknown,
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
        <dt>Improvement vs signed limit</dt>
        <dd className={leg.improvement > 0 ? "positive" : undefined}>
          {money(leg.improvement)}
        </dd>
        <dt>Settlement account</dt>
        <dd className="inst-id">{leg.account}</dd>
      </dl>
    </>
  );
}

type Draft = {
  asset: string;
  side: string;
  quantity: string;
  price: string;
  cost: string;
  fee: string;
  improvement: string;
};

function OrderTicket({
  session,
  busy,
  register,
}: {
  session: Session | null;
  busy: boolean;
  register: (event: FormEvent<HTMLFormElement>) => void;
}) {
  const [draft, setDraft] = useState<Draft>({
    asset: "WHSK",
    side: "SELL",
    quantity: "",
    price: "",
    cost: "0",
    fee: "0",
    improvement: "0.000001",
  });

  const enteredAmount = (value: string) => {
    try {
      return micros(value);
    } catch {
      return null;
    }
  };
  const moneyField = (value: string) => {
    const raw = enteredAmount(value);
    return raw === null ? "—" : money(raw);
  };
  const quantity = Number(draft.quantity);
  const limit = enteredAmount(draft.price);
  const hasQuantity = Number.isSafeInteger(quantity) && quantity > 0;
  const notional =
    hasQuantity && limit !== null
      ? money(BigInt(quantity) * BigInt(limit))
      : "—";
  const update = (key: keyof Draft, value: string) =>
    setDraft((current) => ({ ...current, [key]: value }));
  const buy = draft.side === "BUY";
  return (
    <form className="inst-limit-order" onSubmit={register}>
      <fieldset className="inst-body inst-columns" disabled={busy}>
        <section
          className="trade-card inst-card"
          aria-labelledby="institution-order"
        >
          <div className="inst-ticket-header">
            <div>
              <h2 id="institution-order">{draft.asset}/USDT</h2>
              <span>Limit order</span>
            </div>
            <label>
              Trading asset
              <select
                name="asset"
                aria-label="Trading asset"
                value={draft.asset}
                onChange={(e) => update("asset", e.target.value)}
              >
                {["WHSK", "WETH", "WBTC"].map((asset) => (
                  <option key={asset}>{asset}</option>
                ))}
              </select>
            </label>
          </div>
          <div className="inst-order-side" role="group" aria-label="Order side">
            <button
              type="button"
              aria-pressed={buy}
              onClick={() => update("side", "BUY")}
            >
              Buy
            </button>
            <button
              type="button"
              aria-pressed={!buy}
              onClick={() => update("side", "SELL")}
            >
              Sell
            </button>
            <input type="hidden" name="side" value={draft.side} />
          </div>
          <div className="inst-ticket-amounts">
            <label>
              Quantity (lots)
              <input
                type="number"
                min="1"
                max="1000000000000"
                step="1"
                name="lots"
                required
                value={draft.quantity}
                onChange={(e) => update("quantity", e.target.value)}
              />
            </label>
            <label>
              Limit per lot (USDT)
              <input
                name="price"
                inputMode="decimal"
                required
                value={draft.price}
                onChange={(e) => update("price", e.target.value)}
              />
            </label>
          </div>
          <div className="inst-grid">
            <label>
              Expiry (local time)
              <input
                type="text"
                placeholder="YYYY-MM-DD HH:MM"
                autoComplete="off"
                name="expiry"
                required
              />
            </label>
            <label>
              Minimum retained lots
              <input
                name="reserve"
                type="number"
                min="0"
                step="1"
                defaultValue="0"
                required
              />
            </label>
          </div>
          <label>
            Settlement account
            <input
              name="account"
              placeholder={session?.owner || "Use connected account"}
            />
          </label>
          <label>
            Approved peers (comma-separated)
            <input name="peers" required />
          </label>
          <label className="inst-check">
            <input type="checkbox" name="partial" />
            Allow partial fills
          </label>
        </section>
        <section className="result-card inst-card">
          <h2>Order review</h2>
          <div className="inst-metric">
            <span>
              {draft.side === "SELL"
                ? "Gross proceeds at limit"
                : "Gross spend at limit"}
            </span>
            <strong>{notional}</strong>
          </div>
          <dl className="inst-facts">
            <dt>Quantity</dt>
            <dd>
              {hasQuantity ? lots(quantity) + " " + draft.asset + " lots" : "—"}
            </dd>
            <dt>Limit price</dt>
            <dd>{moneyField(draft.price)}</dd>
          </dl>
          <div className="inst-grid inst-fees">
            {(
              [
                ["cost", "maxCost", "Maximum total cost (USDT)"],
                ["fee", "maxFee", "Maximum service fee (USDT)"],
                [
                  "improvement",
                  "minimumImprovement",
                  "Minimum improvement (USDT)",
                ],
              ] as const
            ).map(([key, name, label]) => (
              <label key={name}>
                {label}
                <input
                  name={name}
                  inputMode="decimal"
                  value={draft[key]}
                  onChange={(e) => update(key, e.target.value)}
                  required
                />
              </label>
            ))}
          </div>
          <button
            className={buy ? "trade-action inst-buy" : "trade-action inst-sell"}
            disabled={session?.role !== "trader"}
          >
            Sign and register order
          </button>
          {!session && (
            <small>Connect an institution account to place the order.</small>
          )}
          {session && session.role !== "trader" && (
            <small>This account has read-only access.</small>
          )}
        </section>
      </fieldset>
    </form>
  );
}

export function InstitutionalTrading({
  signedLimit,
  children,
}: {
  signedLimit: boolean;
  children: ReactNode;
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
  const [history, setHistory] = useState<OrderSummary[]>([]);
  useEffect(() => {
    if (!session) return;
    let active = true;
    request<OrderSummary[]>(session.token, "/orders")
      .then((rows) => {
        if (active) setHistory(rows);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [session, order]);
  const trader = session?.role === "trader";
  useEffect(() => {
    if (!preview?.expires) return;
    const handle = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(handle);
  }, [preview]);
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
    if (busy) return;
    setBusy(true);
    setError("");
    setNote("");
    try {
      await action();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  async function connect(rawCredential: string, orderId = "") {
    const token = rawCredential.trim();
    if (!token) {
      setError("Enter your institution access token.");
      return;
    }
    await run(async () => {
      const account = await request<Omit<Session, "token">>(token, "/session");
      setSession({ ...account, token });
      setEntry("");
      setShowConnect(false);
      setShowToken(false);
      if (orderId) {
        setId(orderId);
        setOrder(await request<Order>(token, orderPath(orderId)));
      }
    });
  }

  function disconnect() {
    setSession(null);
    setId("");
    setOrder(null);
    setPreview(null);
    setHistory([]);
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

  async function register(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!session || !trader) return;
    const data = new FormData(e.currentTarget);
    await run(async () => {
      if (!window.ethereum)
        throw Error("Connect the authorized EVM wallet to sign the mandate.");
      const [wallet] = await window.ethereum.request({
        method: "eth_requestAccounts",
      });
      if (!wallet || getAddress(wallet) !== getAddress(session.owner))
        throw Error("Select the registered institution wallet.");
      const integer = (name: string) => {
        const value = Number(field(data, name));
        if (!Number.isSafeInteger(value))
          throw Error("Enter a whole number of lots.");
        return value;
      };
      const mandate = {
        scope: session.scope,
        owner: session.owner,
        account: getAddress(field(data, "account") || session.owner),
        asset: field(data, "asset"),
        side: field(data, "side"),
        lots: integer("lots"),
        limitMicroUSDTPerLot: micros(field(data, "price")),
        maxCost: micros(field(data, "maxCost")),
        maxFee: micros(field(data, "maxFee")),
        minimumImprovement: micros(field(data, "minimumImprovement")),
        minimumRemainingLots: integer("reserve"),
        approvedPeers: field(data, "peers")
          .split(",")
          .map((s) => getAddress(s.trim()))
          .sort(),
        partial: data.has("partial"),
        expiry: localTimestamp(field(data, "expiry"), "expiry"),
        nonce: randomHash(),
        salt: randomHash(),
        settlement: "MOCK",
        benchmark: "SIGNED_LIMIT",
      };
      const { digest } = await forAccount<{ digest: string }>(
        "/commitment",
        mandate,
      );
      const canonical = JSON.stringify(mandate, Object.keys(mandate).sort());
      if (
        !isHex(digest) ||
        keccak256(stringToHex("HSK Private Mandate v1\0" + canonical)) !==
          digest
      )
        throw Error("Commitment does not match the displayed order.");
      const signature = await window.ethereum.request({
        method: "personal_sign",
        params: [digest, wallet],
      });
      const { orderId } = await forAccount<{ orderId: string }>("/orders", {
        order: mandate,
        signature,
      });
      setId(orderId);
      setOrder(null);
      setPreview(null);
      setAi(null);
      setTab("Orders");
      setNote("Signed order registered.");
      setOrder(await forAccount<Order>(orderPath(orderId)));
    });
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
                onChange={async (e) => {
                  const file = e.currentTarget.files?.[0];
                  e.currentTarget.value = "";
                  if (!file) return;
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
                    const orderId =
                      "orderId" in data ? data.orderId : undefined;
                    if (orderId !== undefined && typeof orderId !== "string")
                      throw Error();
                    if (orderId) orderPath(orderId);
                    await connect(data.accessToken, orderId);
                  } catch {
                    setError("Invalid session file.");
                  }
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
              void connect(entry);
            }}
          >
            <label>
              Access token
              <input
                type={showToken ? "text" : "password"}
                autoComplete="off"
                spellCheck={false}
                required
                value={entry}
                onChange={(e) => setEntry(e.target.value)}
              />
            </label>
            <button
              type="button"
              aria-pressed={showToken}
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
      {signedLimit ? (
        <OrderTicket session={session} busy={busy} register={register} />
      ) : (
        children
      )}

      {session && (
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
                  <h2>Signed orders</h2>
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
                          disabled={!ttl || !precise}
                          onClick={() =>
                            void run(async () => {
                              const permission = preview;
                              setPreview(null);
                              const r = await forAccount<Preview>(
                                orderPath(id) + "/settle",
                                {
                                  planHash: permission.planHash,
                                  expires: permission.expires,
                                },
                              );
                              setNote(
                                r.status === "MOCK_SETTLED"
                                  ? "Settlement confirmed."
                                  : "No eligible plan.",
                              );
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
                          ? "Settlement recorded."
                          : "Preview an open order to review its fill and fees."}
                    </p>
                  )}
                  {order?.fills.map((leg) => (
                    <div key={leg.tradeId} className="inst-fill">
                      <h3>Fill receipt</h3>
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
