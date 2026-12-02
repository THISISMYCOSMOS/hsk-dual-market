import { preorderError } from "./preorderText";
import { useEffect, useRef, useState } from "react";
import { parseUnits } from "viem";
import { RetailPreorder, PreorderHistory } from "./Preorders";
import { InstitutionalTrading } from "./InstitutionalTrading";
import { api } from "./engine";
import "./dual.css";

export type Result = {
  status: string;
  mode: string;
  amount: number;
  side: string;
  asset: string;
  total: number | string | null;
  seller: number | string | null;
  buyer: number | string | null;
  unit: string;
  legs: { label: string; qty: number }[];
  referenceLegs?: { label: string; qty: number }[];
  routeCosts?: {
    total: number;
    service: number;
    settlement: number;
    network: number;
    approval?: number;
    buffer?: number;
    other?: number;
    benchmark: number | null;
  } | null;
  traderCosts?: Result["routeCosts"];
  details: Record<string, unknown>;
};
type Side = "Buy" | "Sell";
type Pair = {
  asset: string;
  currency: string;
  lotDecimals: number;
  defaultAmount: string;
  limits: Record<Side, string>;
};
const cash: Pair = {
  asset: "USD",
  currency: "HKD",
  lotDecimals: 0,
  defaultAmount: "10000",
  limits: { Sell: "7.79", Buy: "7.81" },
};

const fmt = (v: number) =>
  new Intl.NumberFormat("en-US", { maximumFractionDigits: 5 }).format(v);
const gain = (v: Result["total"] | undefined) =>
  v == null
    ? "N/A"
    : (Number(v) > 0 ? "+" : "") +
      (Number(v) !== 0 && Math.abs(Number(v)) < 0.00001
        ? Number(v).toLocaleString("en-US", { maximumFractionDigits: 6 })
        : fmt(Number(v)));
const costLabels = {
  service: "Service / ops",
  settlement: "Settlement",
  network: "Gas",
  approval: "Approval",
  buffer: "Buffer",
  other: "Other",
} as const;

function RouteCosts({
  result,
  institution,
}: {
  result: Result | null;
  institution: boolean;
}) {
  if (!result) return null;
  const costs = institution ? result.routeCosts : result.traderCosts;
  const format = (value: number) =>
    value.toLocaleString("en-US", {
      minimumFractionDigits: result.unit === "HKD" ? 2 : 0,
      maximumFractionDigits: 6,
    });
  const l2 = result.details.l2FeeWei;
  const hasReceiptGas = typeof l2 === "string" && /^\d+$/.test(l2);
  if (
    !costs &&
    !hasReceiptGas &&
    result.mode !== "Historical Replay" &&
    result.mode !== "Mainnet Quote"
  )
    return null;
  return (
    <div className="route-costs" role="group" aria-label="Route costs">
      {costs ? (
        <>
          <div className="cost-total">
            <span>Estimated route costs</span>
            <strong>
              {format(costs.total)} {result.unit}
            </strong>
          </div>
          <ul>
            {(Object.keys(costLabels) as (keyof typeof costLabels)[]).map(
              (key) => {
                const value = costs[key];
                if (
                  value == null ||
                  (!value && ["approval", "buffer", "other"].includes(key))
                )
                  return null;
                return (
                  <li key={key}>
                    <span>{costLabels[key]}</span> <b>{format(value)}</b>
                  </li>
                );
              },
            )}
          </ul>
          {institution && costs.benchmark != null && (
            <small>
              Single market maker · {format(costs.benchmark)} {result.unit} in
              costs
            </small>
          )}
          {!institution && costs.benchmark != null && costs.benchmark > 0 && (
            <small>
              DEX benchmark cost credit · {format(costs.benchmark)}{" "}
              {result.unit}
            </small>
          )}
          {result.legs.some((leg) => leg.label === "DEX") && (
            <small>DEX swap fee included in quoted price.</small>
          )}
        </>
      ) : result.mode === "Historical Replay" ? (
        <small>Itemized historical costs unavailable.</small>
      ) : result.mode === "Mainnet Quote" ? (
        <small>DEX fee included in quote · gas unestimated.</small>
      ) : null}
      {hasReceiptGas && (
        <small>
          Receipt L2 gas ·{" "}
          {(Number(l2) / 1e18).toLocaleString("en-US", {
            maximumSignificantDigits: 6,
          })}{" "}
          HSK
        </small>
      )}
    </div>
  );
}

function Route({ result }: { result: Result | null }) {
  const legs = result?.legs.length ? result.legs : result?.referenceLegs;
  if (!result || !legs?.length)
    return (
      <div className="route-empty">
        {result ? "No available route quote" : "—"}
      </div>
    );
  let cumulative = 0,
    previous = 0;
  const segments = legs.map((l) => {
    cumulative += l.qty;
    const end = Math.round((100 * cumulative) / result.amount);
    const share = end - previous;
    previous = end;
    return { ...l, share };
  });
  return (
    <>
      <div
        className="route-bar"
        aria-label={"Share of " + fmt(result.amount) + " " + result.asset}
      >
        {segments.map((l, i) => (
          <div
            key={i}
            title={l.label + " · " + fmt(l.qty) + " " + result.asset}
            style={{ flexGrow: l.qty }}
          >
            {l.share >= 6 && l.share + "%"}
          </div>
        ))}
      </div>
      <div className="route-legend">
        {segments.map((l, i) => (
          <div key={i}>
            <span>{l.label}</span>
            <strong>
              {fmt(l.qty)} {result.asset}
            </strong>
          </div>
        ))}
      </div>
    </>
  );
}

export function DualMarket() {
  const [signedLimit, setSignedLimit] = useState(false);
  const [institution, setInstitution] = useState(false),
    [mode, setMode] = useState("simulation");
  const [readOnly, setReadOnly] = useState(false);
  const [side, setSide] = useState<Side>("Sell"),
    [amount, setAmount] = useState("1000");
  const [retailRate, setRetailRate] = useState("");
  const [price, setPrice] = useState("7.79");
  const [dex, setDex] = useState(true);
  const [peers, setPeers] = useState(["B", "C", "D", "E"]),
    [routes, setRoutes] = useState(["Institution", "Market Maker"]),
    [expiryHours, setExpiryHours] = useState("1");
  const [result, setResult] = useState<Result | null>(null),
    [status, setStatus] = useState(""),
    [error, setError] = useState("");
  const [intent, setIntent] = useState(""),
    [intentError, setIntentError] = useState("");
  const generation = useRef(0),
    busy = useRef(false);
  const [forkAvailable, setForkAvailable] = useState(false),
    [forkPrice, setForkPrice] = useState("0.080");
  const [minSaving, setMinSaving] = useState("0.001"),
    [maxCost, setMaxCost] = useState("0.05");
  const [pending, setPending] = useState("");
  const [network, setNetwork] = useState("Mock"),
    [delivery, setDelivery] = useState("Mock"),
    [executionCode, setExecutionCode] = useState("");
  const [markets, setMarkets] = useState<Pair[]>([]);
  const [pair, setPair] = useState<Pair>(cash);
  const [retailPreorder, setRetailPreorder] = useState(true);
  const [venueLimit, setVenueLimit] = useState(false);
  const preorder = institution ? venueLimit : retailPreorder;
  const [placing, setPlacing] = useState(false);
  const [receipts, setReceipts] = useState<
    Record<"retail" | "institution", string[]>
  >(() => {
    const saved = (market: string): string[] => {
      try {
        const ids: unknown = JSON.parse(
          sessionStorage.getItem("hsk-preorders-" + market) ?? "[]",
        );
        return Array.isArray(ids)
          ? ids.filter((v): v is string => typeof v === "string")
          : [];
      } catch {
        return [];
      }
    };
    return { retail: saved("retail"), institution: saved("institution") };
  });
  const marketKey = institution ? "institution" : "retail";
  function remember(id: string) {
    setReceipts((previous) => {
      const ids = [id, ...previous[marketKey].filter((item) => item !== id)];
      sessionStorage.setItem("hsk-preorders-" + marketKey, JSON.stringify(ids));
      return { ...previous, [marketKey]: ids };
    });
  }
  const [receiptToken, setReceiptToken] = useState("");
  const signedOrder = institution && (signedLimit || readOnly);
  const ticketBusy =
    placing || !!pending || !!receiptToken || status === "Searching";
  function orderTab(next: "market" | "limit" | "signed") {
    if (next === (signedOrder ? "signed" : preorder ? "limit" : "market"))
      return;
    clear(false);
    setSignedLimit(next === "signed");
    if (next === "signed") return;
    if (institution) setVenueLimit(next === "limit");
    else setRetailPreorder(next === "limit");
  }
  async function placePrivate() {
    if (busy.current) return;
    busy.current = true;
    setPlacing(true);
    setError("");
    try {
      await quote(0, remember);
    } catch (e) {
      setError(
        preorderError(e instanceof Error ? e.message : "Pre-order failed."),
      );
    } finally {
      busy.current = false;
      setPlacing(false);
    }
  }
  useEffect(() => {
    api<{ network: string; markets: Pair[] }>("/institutional/execution")
      .then((r) => {
        setNetwork(r.network);
        setMarkets(r.markets ?? [cash]);
        const token = sessionStorage.getItem("hsk-private-receipt");
        if (token && r.network !== "Mock") {
          setInstitution(true);
          setSignedLimit(false);
          setMode("private");
          setDelivery(r.network);
          setVenueLimit(false);
          setReceiptToken(token);
          setStatus("Submitting");
          setAmount("10000");
          setResult(null);
        }
      })
      .catch(() => setMarkets([cash]));
  }, []);
  useEffect(() => {
    if (!receiptToken) return;
    let active = true,
      timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const resp = await fetch("/engine/institutional/settlement", {
          headers: { Authorization: "Bearer " + receiptToken },
        });
        if (!resp.ok) throw Error("Receipt unavailable");
        const r: Result = await resp.json();
        if (!active) return;
        setSide(r.side as Side);
        const restored = markets.find(
          (p) => p.asset === r.asset && p.currency === r.unit,
        );
        if (restored) {
          setPair(restored);
          setPrice(restored.limits[r.side as Side]);
        }
        setAmount(String(r.amount));
        setResult((previous) =>
          r.status === "Submitting" && previous?.total != null ? previous : r,
        );
        setStatus(r.status);
        setError("");
        if (r.status !== "Submitting") {
          sessionStorage.removeItem("hsk-private-receipt");
          setReceiptToken("");
          return;
        }
      } catch {
        if (active) setError("Awaiting settlement receipt");
      }
      if (active) timer = setTimeout(poll, 1000);
    }
    void poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [receiptToken, markets]);
  useEffect(() => {
    api<{ mode: string }>("/agent/status")
      .then((s) => {
        if (s.mode === "READ_ONLY") {
          setReadOnly(true);
          setMode((current) => (current === "private" ? current : "live"));
          setRetailPreorder(false);
        }
        if (s.mode === "FORK") {
          setForkAvailable(true);
          setMode((current) => (current === "private" ? current : "fork"));
          setRetailPreorder(false);
          const saved = sessionStorage.getItem("hsk-fork-primary");
          if (saved) {
            setPending(saved);
            setStatus("Submitting");
            setResult(null);
          }
        }
      })
      .catch(() => {});
  }, []);
  useEffect(() => {
    if (!pending) return;
    let active = true,
      timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const r = await api<Result>("/retail/orders/" + pending + "/result");
        if (!active) return;
        if (r.status !== "Submitting") {
          sessionStorage.removeItem("hsk-fork-primary");
          setPending("");
          setResult(r);
          setStatus(r.status);
          setError("");
          return;
        }
      } catch {
        if (active) setError("Awaiting order reconciliation");
      }
      if (active) timer = setTimeout(poll, 1000);
    };
    void poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [pending]);
  const asset = institution ? pair.asset : "WHSK";
  const quoteCurrency = institution ? pair.currency : "USDT";
  const indicative =
    mode === "simulation" || (institution && delivery === "Mock");
  const marketStatus = institution
    ? delivery === "Mock"
      ? "Indicative quotes"
      : delivery
    : mode === "live"
      ? "HashKey Chain · 177 · Quotes only"
      : mode === "fork"
        ? "HashKey Chain fork · 31337"
        : "Local order book";
  const scenario = institution && delivery !== "Mock" ? "direct" : "showcase";
  const nextBook = useRef(0);
  function clear(keepEstimate = true) {
    ++generation.current;
    nextBook.current = 0;
    const retain = keepEstimate && result != null;
    if (!retain) setResult(null);
    setStatus(retain ? "Previous result" : "");
    setError("");
    setIntentError("");
  }
  function market(next: boolean) {
    if (institution === next) return;
    clear(false);
    setInstitution(next);
    setMode(
      next
        ? "private"
        : readOnly
          ? "live"
          : forkAvailable
            ? "fork"
            : "simulation",
    );
    setRetailRate("");
    setDelivery("Mock");
    setExecutionCode("");
    const initialPair =
      markets.find((p) => p.asset === "WETH" && p.currency === "USD") ?? cash;
    const initialSide = next ? "Buy" : "Sell";
    setAmount(next ? initialPair.defaultAmount : "1000");
    setSide(initialSide);
    setPair(next ? initialPair : cash);
    setPrice(next ? initialPair.limits.Buy : cash.limits.Sell);
    setDex(true);
    setIntent("");
  }
  function changeSide(next: Side) {
    clear(false);
    setSide(next);
    setRetailRate("");
    setPrice(pair.limits[next]);
  }
  function changePair(next: Pair) {
    clear(false);
    if (pair.asset !== next.asset) setAmount(next.defaultAmount);
    setPair(next);
    setPrice(next.limits[side]);
    setIntent("");
    if (network === "HSK Testnet" && next.asset !== "USD") {
      setDelivery("Mock");
      setExecutionCode("");
    }
  }
  function checkQuantity() {
    const quantity = institution
      ? pair.lotDecimals
        ? new RegExp("^(0|[1-9][0-9]*)(\\.[0-9]{1," + pair.lotDecimals + "})?$")
        : /^(0|[1-9][0-9]*)$/
      : /^(0|[1-9][0-9]{0,6})(\.[0-9]{1,18})?$/;
    if (
      amount.length > 32 ||
      !quantity.test(amount) ||
      Number(amount) <= 0 ||
      (institution && parseUnits(amount, pair.lotDecimals) > 10_000_000n)
    )
      throw Error(
        institution
          ? `Enter a positive ${asset} amount, up to 10 million lots of ${10 ** -pair.lotDecimals}.`
          : "Enter a positive WHSK quantity, up to 18 decimals.",
      );
  }
  async function quote(sample: number, reserve?: (id: string) => void) {
    checkQuantity();
    if (
      !institution &&
      mode === "simulation" &&
      retailRate &&
      (!/^\d{1,10}(\.\d{1,6})?$/.test(retailRate) || Number(retailRate) <= 0)
    )
      throw Error("Enter a positive limit price with up to 6 decimal places.");
    if (!institution)
      return api<Result>("/retail/preview", {
        mode,
        side,
        amount,
        scenario,
        sample,
        limitPrice:
          mode === "simulation" && retailRate ? retailRate : undefined,
        allowDex: dex,
      });
    if (!reserve && delivery !== "Mock" && !executionCode)
      throw Error("Enter your execution authorization.");
    if (
      !/^\d+(\.\d{1,6})?$/.test(price) ||
      Number(price) <= 0 ||
      price.length > 24
    )
      throw Error(
        reserve ? "Enter a valid limit price." : "Check the limit price.",
      );
    const factor = 10n ** BigInt(pair.lotDecimals);
    const scaledPrice =
      (parseUnits(price, 6) + (side === "Sell" ? factor - 1n : 0n)) / factor;
    if (scaledPrice <= 0n || scaledPrice > 10_000_000_000n)
      throw Error("Approved price is outside the supported range.");
    const { privateOrder } = await import("./privateOrder");
    return privateOrder(
      asset,
      quoteCurrency,
      side,
      Number(parseUnits(amount, pair.lotDecimals)),
      scenario,
      Number(scaledPrice),
      peers,
      routes,
      Number(expiryHours),
      reserve ? "Mock" : delivery,
      reserve ? "" : executionCode,
      (token) => sessionStorage.setItem("hsk-private-receipt", token),
      sample,
      !reserve && delivery === "Mock",
      reserve,
    );
  }
  async function run(sign = false) {
    if (busy.current || pending || receiptToken) return;
    const id = ++generation.current;
    busy.current = true;
    if (!institution && !indicative) setResult(null);
    setError("");
    setStatus("Searching");
    try {
      checkQuantity();
      let r: Result;
      if (mode === "fork" && !sign) {
        r = await api<Result>("/retail/route-preview", {
          side,
          amount,
          limitPrice: forkPrice,
          minSaving,
          maxCost,
          allowDex: dex,
        });
      } else if (mode === "fork") {
        const { submitFork } = await import("./forkOrder");
        await submitFork(
          side,
          amount,
          forkPrice,
          minSaving,
          maxCost,
          dex,
          (id) => {
            sessionStorage.setItem("hsk-fork-primary", id);
            setPending(id);
            setStatus("Submitting");
          },
        );
        return;
      } else if (mode === "live") {
        r = await api<Result>("/retail/live", { side, amount });
      } else {
        r = await quote(nextBook.current);
      }
      if (id === generation.current) {
        if (institution && r.status === "Submitting")
          setReceiptToken(sessionStorage.getItem("hsk-private-receipt") ?? "");
        if (indicative && scenario === "showcase")
          nextBook.current = (nextBook.current + 1) % 5;
        setResult((previous) =>
          r.status === "Submitting" && previous?.total != null ? previous : r,
        );
        setStatus(r.status);
      }
    } catch (e) {
      if (id === generation.current) {
        setResult(null);
        setStatus(
          mode === "fork" && sessionStorage.getItem("hsk-fork-primary")
            ? "Submitting"
            : "Failed",
        );
        setError(e instanceof Error ? e.message : "Request failed");
      }
    } finally {
      if (id === generation.current) busy.current = false;
    }
  }
  function parseDraft() {
    // Parse explicit terms locally so private drafts stay in the browser.
    const m =
      /^(buy|sell)\s+([\d,]+(?:\.\d+)?)\s+([a-z]+)(?:\s+at\s+(\d+(?:\.\d{1,6})?)\s+([a-z]+))?$/i.exec(
        intent.trim(),
      );
    if (
      !m ||
      m[3].toLowerCase() !== asset.toLowerCase() ||
      (m[4] && (!institution || m[5].toUpperCase() !== quoteCurrency))
    ) {
      setIntentError("Check the asset, quantity and supported terms.");
      return;
    }
    const next = m[1].toLowerCase() === "buy" ? "Buy" : "Sell";
    changeSide(next);
    setAmount(m[2].replaceAll(",", ""));
    if (m[4]) setPrice(m[4]);
  }
  const title = "Total estimated net savings";
  const savings = result?.total;
  const hasInstitutionalRoute =
    institution &&
    !!result?.legs.length &&
    (status === "Route Found" ||
      status === "Confirmed" ||
      status === "Archived result");
  const comparisonNote =
    hasInstitutionalRoute && result?.details.baseline == null
      ? "No single market maker quoted the full order."
      : hasInstitutionalRoute && Number(result?.total) === 0
        ? "Same net cost as the best full-size market-maker quote."
        : "";
  const txHash = result?.details.txHash;
  const counterValue = result?.details.net ?? result?.details.referenceNet;
  const currentCounter =
    result?.asset === asset &&
    result.side === side &&
    result.unit === quoteCurrency &&
    typeof counterValue === "number" &&
    Number.isFinite(counterValue) &&
    status !== "Previous result" &&
    status !== "Searching";

  const draftControls = mode !== "live" && (
    <div className="order-draft">
      <div className="apply-draft">
        <label>
          Order draft
          <input
            value={intent}
            onChange={(e) => setIntent(e.target.value)}
            disabled={ticketBusy}
          />
        </label>
        <button
          type="button"
          className="outline"
          disabled={ticketBusy || !intent.trim()}
          onClick={parseDraft}
        >
          Apply draft
        </button>
      </div>
      {intentError && (
        <p role="alert" className="error-msg">
          {intentError}
        </p>
      )}
    </div>
  );
  const desk = (
    <>
      <section className="panels exchange-panels">
        <section className="trade-card" aria-label="Order entry">
          <header className="market-pair">
            <h1>
              {asset} / {quoteCurrency}
            </h1>
            <span>{preorder ? "Limit order" : "Market execution"}</span>
          </header>
          {preorder && !institution ? (
            <RetailPreorder side={side} amount={amount} remember={remember} />
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (preorder) void placePrivate();
                else void run();
              }}
            >
              <fieldset
                disabled={
                  placing ||
                  !!pending ||
                  !!receiptToken ||
                  status === "Searching"
                }
                className="order-fields"
              >
                <div className="input-box trade-quantity">
                  <div
                    className="side-switch exchange-side"
                    role="group"
                    aria-label="Order side"
                  >
                    {(["Buy", "Sell"] as const).map((option) => (
                      <button
                        key={option}
                        type="button"
                        aria-pressed={side === option}
                        data-side={option.toLowerCase()}
                        onClick={() => {
                          if (option !== side) changeSide(option);
                        }}
                      >
                        {option}
                      </button>
                    ))}
                  </div>
                  <input
                    aria-label={asset + " quantity"}
                    autoComplete="off"
                    inputMode="decimal"
                    value={amount.replace(/^\d+/, (n) =>
                      n.replace(/\B(?=(\d{3})+(?!\d))/g, ","),
                    )}
                    onChange={(e) => {
                      clear();
                      setAmount(e.target.value.replaceAll(",", ""));
                    }}
                  />
                  {institution ? (
                    <select
                      className="pair-picker"
                      aria-label="Trading asset"
                      value={asset}
                      onChange={(e) => {
                        const options = markets.filter(
                          (p) => p.asset === e.target.value,
                        );
                        changePair(
                          options.find((p) => p.currency === quoteCurrency) ??
                            options[0],
                        );
                      }}
                    >
                      {[...new Set(markets.map((p) => p.asset))].map((a) => (
                        <option key={a}>{a}</option>
                      ))}
                    </select>
                  ) : (
                    <strong className="asset-symbol">{asset}</strong>
                  )}
                </div>
                <button
                  type="button"
                  className="swap-side"
                  aria-label="Reverse order side"
                  onClick={() => changeSide(side === "Sell" ? "Buy" : "Sell")}
                >
                  ↓
                </button>
                <div className="input-box counter">
                  <span>
                    {preorder
                      ? "Quote currency"
                      : side === "Sell"
                        ? "Estimated proceeds"
                        : "Estimated spend"}
                  </span>
                  <strong>
                    {!preorder && currentCounter ? fmt(counterValue) : "—"}
                  </strong>
                  {!institution && (
                    <span className="quote-unit">{quoteCurrency}</span>
                  )}
                  {institution && (
                    <select
                      className="pair-picker"
                      aria-label="Settlement currency"
                      value={quoteCurrency}
                      onChange={(e) =>
                        changePair(
                          markets.find(
                            (p) =>
                              p.asset === asset &&
                              p.currency === e.target.value,
                          )!,
                        )
                      }
                    >
                      {markets
                        .filter((p) => p.asset === asset)
                        .map((p) => (
                          <option key={p.currency}>{p.currency}</option>
                        ))}
                    </select>
                  )}
                </div>
                {!preorder &&
                  (institution || mode === "simulation" || mode === "fork") && (
                    <label className="order-rate">
                      {side === "Sell"
                        ? "Minimum sale price"
                        : "Maximum purchase price"}{" "}
                      · {quoteCurrency}/{asset}
                      <input
                        inputMode="decimal"
                        autoComplete="off"
                        value={
                          institution
                            ? price
                            : mode === "fork"
                              ? forkPrice
                              : retailRate
                        }
                        onChange={(e) => {
                          clear();
                          (institution
                            ? setPrice
                            : mode === "fork"
                              ? setForkPrice
                              : setRetailRate)(e.target.value);
                        }}
                      />
                    </label>
                  )}
                {preorder && (
                  <div className="limit-terms">
                    <label>
                      {side === "Sell"
                        ? "Minimum sale price"
                        : "Maximum purchase price"}{" "}
                      · {quoteCurrency}/{asset}
                      <input
                        required
                        inputMode="decimal"
                        value={price}
                        onChange={(e) => setPrice(e.target.value)}
                      />
                    </label>
                    <label>
                      Expiry (hours)
                      <input
                        required
                        type="number"
                        min="1"
                        step="1"
                        value={expiryHours}
                        onChange={(e) => setExpiryHours(e.target.value)}
                      />
                    </label>
                  </div>
                )}
                {(institution || !preorder) && mode !== "live" && (
                  <fieldset className="execution-controls">
                    <legend>Execution controls</legend>
                    {institution ? (
                      <>
                        <div
                          className="route-permissions"
                          role="group"
                          aria-label="Approved counterparties"
                        >
                          <span>Counterparties</span>
                          {["B", "C", "D", "E"].map((peer) => (
                            <label key={peer}>
                              <input
                                type="checkbox"
                                checked={peers.includes(peer)}
                                onChange={(e) => {
                                  clear();
                                  setPeers((current) =>
                                    e.target.checked
                                      ? [...current, peer]
                                      : current.filter((p) => p !== peer),
                                  );
                                }}
                              />{" "}
                              {peer}
                            </label>
                          ))}
                        </div>
                        <div
                          className="route-permissions"
                          role="group"
                          aria-label="Allowed routes"
                        >
                          <span>Allowed routes</span>
                          {["Institution", "Market Maker"].map((route) => (
                            <label key={route}>
                              <input
                                type="checkbox"
                                checked={routes.includes(route)}
                                onChange={(e) => {
                                  clear();
                                  setRoutes((current) =>
                                    e.target.checked
                                      ? [...current, route]
                                      : current.filter((r) => r !== route),
                                  );
                                }}
                              />{" "}
                              {route}
                            </label>
                          ))}
                        </div>
                        {!preorder && network !== "Mock" && (
                          <div className="control-grid">
                            <label>
                              Final settlement
                              <select
                                value={delivery}
                                onChange={(e) => {
                                  clear(false);
                                  setDelivery(e.target.value);
                                  setExecutionCode("");
                                }}
                              >
                                <option value="Mock">Indicative quote</option>
                                <option
                                  disabled={
                                    network === "HSK Testnet" && asset !== "USD"
                                  }
                                >
                                  {network}
                                </option>
                              </select>
                            </label>
                            {delivery !== "Mock" && (
                              <label>
                                Execution authorization
                                <input
                                  type="password"
                                  autoComplete="off"
                                  value={executionCode}
                                  onChange={(e) =>
                                    setExecutionCode(e.target.value)
                                  }
                                />
                              </label>
                            )}
                          </div>
                        )}
                      </>
                    ) : (
                      <>
                        {mode === "fork" && (
                          <div className="control-grid">
                            <label>
                              Minimum savings (USDT)
                              <input
                                inputMode="decimal"
                                value={minSaving}
                                onChange={(e) => {
                                  clear();
                                  setMinSaving(e.target.value);
                                }}
                              />
                            </label>
                            <label>
                              Maximum cost (USDT)
                              <input
                                inputMode="decimal"
                                value={maxCost}
                                onChange={(e) => {
                                  clear();
                                  setMaxCost(e.target.value);
                                }}
                              />
                            </label>
                          </div>
                        )}
                        <label className="route-permissions">
                          <input
                            type="checkbox"
                            checked={dex}
                            onChange={(e) => {
                              clear();
                              setDex(e.target.checked);
                            }}
                          />
                          Allow residual HSKSwap trade
                        </label>
                      </>
                    )}
                    {preorder && draftControls}
                  </fieldset>
                )}
                {mode === "fork" ? (
                  <div className="trade-actions">
                    <button type="submit" className="outline">
                      Preview route
                    </button>
                    <button
                      type="button"
                      className="trade-action market-action"
                      data-side={side.toLowerCase()}
                      onClick={() => void run(true)}
                    >
                      {pending ? "Confirming…" : "Sign & execute"}
                    </button>
                  </div>
                ) : (
                  <button
                    className="trade-action market-action"
                    data-side={side.toLowerCase()}
                    disabled={status === "Searching"}
                  >
                    {preorder
                      ? placing
                        ? "Placing…"
                        : "Place conditional order"
                      : status === "Searching"
                        ? "Searching…"
                        : mode === "live"
                          ? "Get Live Quote"
                          : receiptToken
                            ? "Submitting…"
                            : institution && delivery !== "Mock"
                              ? "Submit trade"
                              : "Get quote"}
                  </button>
                )}
              </fieldset>
            </form>
          )}
        </section>
        {preorder ? (
          <PreorderHistory
            key={marketKey}
            institution={institution}
            ids={receipts[marketKey]}
          />
        ) : (
          <section
            className="result-card"
            aria-label="Trade result"
            aria-live="polite"
          >
            <h2>
              {savings != null &&
              (status === "Previous result" || status === "Searching")
                ? "Previous Net Savings Estimate"
                : title}
            </h2>
            <div className="saving-value">
              <div
                className={"saving " + (Number(savings) > 0 ? "positive" : "")}
              >
                {!result && !error ? "—" : gain(savings)}
              </div>
              <span>{result?.unit ?? quoteCurrency}</span>
            </div>
            {comparisonNote && (
              <small className="comparison-note">{comparisonNote}</small>
            )}
            <RouteCosts result={result} institution={institution} />
            <h2>
              {result?.details.referenceOnly
                ? "Original route estimate"
                : "Execution Route"}
            </h2>
            {result?.details.referenceNet != null && (
              <small>
                {side === "Sell" ? "Estimated proceeds" : "Estimated spend"} ·{" "}
                {fmt(Number(result.details.referenceNet))} {result.unit}
                {result.details.referenceOnly ? " · Quote only" : ""}
              </small>
            )}
            <Route result={result} />
            {draftControls}

            {typeof txHash === "string" && result && (
              <dl className="receipt-fields">
                <dt>Transaction hash</dt>
                <dd>
                  <code>{txHash}</code>
                </dd>
                {result.details.chainId != null && (
                  <>
                    <dt>Chain ID</dt>
                    <dd>{String(result.details.chainId)}</dd>
                  </>
                )}
                {result.details.balancesReconciled === true && (
                  <>
                    <dt>Token balances</dt>
                    <dd>Reconciled</dd>
                  </>
                )}
              </dl>
            )}
          </section>
        )}
      </section>
      <footer>
        <span>{marketStatus}</span>
        <span
          className="foot-actions"
          role="status"
          aria-label="Execution status"
        >
          {status === "Confirmed" ? "✓ Confirmed" : status}
        </span>
      </footer>
      {error && (
        <p className="error-msg" role="alert">
          {error.slice(0, 180)}
        </p>
      )}
    </>
  );
  return (
    <main className="workspace" lang="en">
      <header className="mast">
        <div className="wordmark">
          <span className="mark" aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
          HSK Dual-Market
        </div>
        <nav aria-label="Market">
          <button
            type="button"
            aria-pressed={!institution}
            disabled={institution && ticketBusy}
            onClick={() => market(false)}
          >
            Retail
          </button>
          <button
            type="button"
            aria-pressed={institution}
            disabled={!institution && ticketBusy}
            onClick={() => market(true)}
          >
            Institutional
          </button>
        </nav>
      </header>
      <div
        className="order-tabs exchange-tabs"
        role="group"
        aria-label="Order type"
      >
        <button
          type="button"
          disabled={ticketBusy || (readOnly && institution)}
          aria-pressed={!signedOrder && !preorder}
          onClick={() => orderTab("market")}
        >
          Market
        </button>
        <button
          type="button"
          disabled={ticketBusy || readOnly}
          aria-pressed={!signedOrder && preorder}
          onClick={() => orderTab("limit")}
        >
          {institution ? "Venue limit" : "Limit"}
        </button>
        {institution && (
          <button
            type="button"
            disabled={ticketBusy}
            aria-pressed={signedOrder}
            onClick={() => orderTab("signed")}
          >
            Signed limit
          </button>
        )}
      </div>
      <div className="inst-view" hidden={!institution}>
        <InstitutionalTrading signedLimit={signedOrder}>
          {institution && !signedOrder ? desk : null}
        </InstitutionalTrading>
      </div>
      {!institution && desk}
    </main>
  );
}
