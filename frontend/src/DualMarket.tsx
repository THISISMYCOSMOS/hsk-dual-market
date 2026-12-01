import { preorderError } from "./preorderText";
import { useEffect, useRef, useState } from "react";
import { parseUnits } from "viem";
import { RetailPreorder, PreorderHistory } from "./Preorders";
import { InstitutionDesk } from "./InstitutionDesk";
import { AgentQuery } from "./AgentQuery";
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
const modeNames: Record<string, string> = {
  replay: "Historical Replay",
  simulation: "Retail Simulation",
  live: "Mainnet Quote",
  private: "Private demo",
  fork: "HSK Fork",
};
const names: Record<string, string> = {
  showcase: "Rotating demo books",
  direct: "Full direct match",
  mixed: "Mixed route",
  costly: "High settlement cost",
  empty: "No opposite order",
};

const costLabels = {
  service: "Service / ops",
  settlement: "Settlement",
  network: "Gas",
  approval: "Approval",
  buffer: "Buffer",
  other: "Other",
} as const;

function RouteCosts({ result }: { result: Result | null }) {
  if (!result) return null;
  const costs =
    result.mode === "Private demo" ? result.routeCosts : result.traderCosts;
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
          {result.mode === "Private demo" && costs.benchmark != null && (
            <small>
              Single market maker · {format(costs.benchmark)} {result.unit} in
              costs
            </small>
          )}
          {result.mode !== "Private demo" &&
            costs.benchmark != null &&
            costs.benchmark > 0 && (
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
  const [privateDesk, setPrivateDesk] = useState(true);
  const [institution, setInstitution] = useState(false),
    [mode, setMode] = useState("simulation");
  const [readOnly, setReadOnly] = useState(false);
  const [side, setSide] = useState<Side>("Sell"),
    [amount, setAmount] = useState("1000");
  const [retailRate, setRetailRate] = useState("");
  const [scenario, setScenario] = useState("showcase"),
    [price, setPrice] = useState("7.79");
  const [dex, setDex] = useState(true);
  const [peers, setPeers] = useState(["B", "C", "D", "E"]),
    [routes, setRoutes] = useState(["Institution", "Market Maker"]),
    [expiryHours, setExpiryHours] = useState("1");
  const [result, setResult] = useState<Result | null>(null),
    [status, setStatus] = useState(""),
    [error, setError] = useState("");
  const [intent, setIntent] = useState(""),
    [intentError, setIntentError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null),
    generation = useRef(0),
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
  const [privatePreorder, setPrivatePreorder] = useState(true);
  const preorder = institution ? privatePreorder : retailPreorder;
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
  function orderTab(next: boolean) {
    if (next !== preorder) {
      clear(false);
      if (institution) setPrivatePreorder(next);
      else setRetailPreorder(next);
    }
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
  const [receiptToken, setReceiptToken] = useState("");
  useEffect(() => {
    api<{ network: string; markets: Pair[] }>("/institutional/execution")
      .then((r) => {
        setNetwork(r.network);
        setMarkets(r.markets ?? [cash]);
        const token = sessionStorage.getItem("hsk-private-receipt");
        if (token && r.network !== "Mock") {
          setInstitution(true);
          setPrivateDesk(false);
          setMode("private");
          setDelivery(r.network);
          setPrivatePreorder(false);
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
          setReadOnly(true); setMode(current => current === "private" ? current : "live"); setRetailPreorder(false);
        }
        if (s.mode === "FORK") {
          setForkAvailable(true);
          setMode(current => current === "private" ? current : "fork");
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
  const demo = mode === "simulation" || (institution && delivery === "Mock");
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
    setPrivateDesk(true);
    if (next) setPrivatePreorder(true);
    setMode(next ? "private" : readOnly ? "live" : forkAvailable ? "fork" : "simulation");
    setScenario("showcase");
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
  async function quote(
    sample: number,
    reserve?: (id: string) => void,
  ) {
    checkQuantity();
    if (
      !institution &&
      mode === "simulation" &&
      retailRate &&
      (!/^\d{1,10}(\.\d{1,6})?$/.test(retailRate) || Number(retailRate) <= 0)
    )
      throw Error("Enter a positive limit price with up to 6 decimal places.");
    if (!institution)
      return api<Result>(
        "/retail/preview",
        {
          mode,
          side,
          amount,
          scenario: mode === "replay" ? "mixed" : scenario,
          sample,
          limitPrice:
            mode === "simulation" && retailRate ? retailRate : undefined,
          allowDex: dex,
        },
      );
    if (!reserve && delivery !== "Mock" && !executionCode)
      throw Error("Enter the one-shot execution code in Details.");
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
  async function run() {
    if (busy.current || pending || receiptToken) return;
    const id = ++generation.current;
    busy.current = true;
    if (!institution && !demo && mode !== "replay") setResult(null);
    setError("");
    setStatus("Searching");
    try {
      checkQuantity();
      let r: Result;
      if (mode === "fork") {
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
        r = await api<Result>(
          "/retail/live",
          { side, amount },
        );
      } else {
        r = await quote(nextBook.current);
      }
      if (id === generation.current) {
        if (institution && r.status === "Submitting")
          setReceiptToken(sessionStorage.getItem("hsk-private-receipt") ?? "");
        if (demo && scenario === "showcase")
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
    // Only the literal demo grammar is accepted. Private free text stays in the browser.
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
    dialog.current?.close();
  }
  const title = "Total estimated net savings";
  const savings = result?.total;
  const hasInstitutionalRoute =
    institution &&
    !!result?.legs.length &&
    (status === "Route Found" || status === "Confirmed" || status === "Archived result");
  const comparisonNote =
    hasInstitutionalRoute && result?.details.baseline == null
      ? "No single market maker quoted the full order."
      : hasInstitutionalRoute && Number(result?.total) === 0
        ? "Same net cost as the best full-size market-maker quote."
        : "";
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
          {["Retail", "Institutional"].map((label, i) => (
            <button
              key={label}
              disabled={
                placing ||
                !!pending ||
                !!receiptToken ||
                status === "Searching"
              }
              aria-pressed={institution === Boolean(i)}
              onClick={() => market(Boolean(i))}
            >
              {label}
            </button>
          ))}
        </nav>
      </header>
      {institution && <nav className="inst-nav" aria-label="Institutional desk">
        <button aria-pressed={privateDesk} disabled={placing || !!receiptToken || status === "Searching"} onClick={()=>setPrivateDesk(true)}>Private order desk</button>
        {!readOnly && markets.length > 0 && <button aria-pressed={!privateDesk} onClick={()=>setPrivateDesk(false)}>Venue execution</button>}
      </nav>}
      <div className="inst-view" hidden={!institution || !privateDesk}><InstitutionDesk /></div>
      {(!institution || !privateDesk) && <>
      <section className="panels">
        <section className="trade-card">
          <div className="order-tabs" role="group" aria-label="Order type">
              <button
                type="button"
                disabled={
                  placing ||
                  !!pending ||
                  !!receiptToken ||
                  status === "Searching"
                }
                aria-pressed={!preorder}
                onClick={() => orderTab(false)}
              >
                {institution && network !== "Mock" ? "Quote / settlement" : "Quote preview"}
              </button>
              <button
                type="button"
                disabled={
                  readOnly || placing ||
                  !!pending ||
                  !!receiptToken ||
                  status === "Searching"
                }
                aria-pressed={preorder}
                onClick={() => orderTab(true)}
              >
                Conditional order
              </button>
          </div>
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
                <div className="input-box">
                  <div
                    className="side-switch"
                    role="group"
                    aria-label="Order side"
                  >
                    {(["Sell", "Buy"] as const).map((option) => (
                      <button
                        key={option}
                        type="button"
                        aria-pressed={side === option}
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
                    <strong>{asset}</strong>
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
                      ? "Settlement currency"
                      : institution
                        ? side === "Sell"
                          ? "Receive after costs"
                          : "Pay including costs"
                        : side === "Sell"
                          ? "Buy"
                          : "Sell"}
                  </span>
                  <strong>
                    {!preorder &&
                    institution &&
                    result?.asset === asset &&
                    result.side === side &&
                    typeof result.details.net === "number" &&
                    status !== "Previous result" &&
                    status !== "Searching"
                      ? result.details.net.toLocaleString("en-US", {
                          maximumFractionDigits: 2,
                        }) + " "
                      : ""}
                    {!institution && quoteCurrency}
                  </strong>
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
                <button
                  className="trade-action"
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
                        : pending || receiptToken
                          ? "Submitting…"
                          : "Auto Trade"}
                </button>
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
            <RouteCosts result={result} />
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
          </section>
        )}
      </section>
      <footer>
        <span>
          {preorder
            ? institution
              ? "Private demo"
              : "Local order book"
            : modeNames[mode]}{" "}
          ·{" "}
          {preorder
            ? institution
              ? "Synthetic quotes"
              : "Signed limit orders"
            : institution
              ? delivery === "Mock"
                ? "Synthetic quotes · simulated matching"
                : delivery + " · Test tokens"
              : mode === "live"
                ? "Chain 177 · Read only"
                : mode === "fork"
                  ? "Chain 31337 · Signed execution"
                  : mode === "simulation"
                    ? "Synthetic quotes"
                    : "UI Preview"}
        </span>
        <span className="foot-actions">
          <span role="status">
            {status === "Confirmed" ? "✓ Confirmed" : status}
          </span>
          {(!preorder || institution) && (
            <button
              disabled={
                placing || !!pending || !!receiptToken || status === "Searching"
              }
              onClick={() => dialog.current?.showModal()}
            >
              Details
            </button>
          )}
        </span>
      </footer>
      {error && (
        <p className="error-msg" role="alert">
          {error.slice(0, 180)}
        </p>
      )}
      <dialog
        ref={dialog}
        onClick={(e) => {
          if (e.target === dialog.current) dialog.current.close();
        }}
      >
        <div className="dialog-title">
          <h2>Order details</h2>
          <button
            onClick={() => dialog.current?.close()}
            aria-label="Close details"
          >
            ×
          </button>
        </div>
        {!institution && (
          <label>
            Market data
            <select
              value={mode}
              onChange={(e) => {
                clear(false);
                setMode(e.target.value);
                setScenario(
                  e.target.value === "simulation" ? "showcase" : "mixed",
                );
              }}
            >
              {!readOnly && <option value="replay">Historical Replay</option>}
              {!readOnly && <option value="simulation">Retail Simulation</option>}
              <option value="live">Live HSKSwap quote</option>
              {forkAvailable && (
                <option value="fork">Signed HSK fork execution</option>
              )}
            </select>
          </label>
        )}
        {(institution || mode === "simulation") && (
          <label>
            Demo scenario
            <select
              value={scenario}
              onChange={(e) => {
                clear();
                setScenario(e.target.value);
              }}
            >
              {(institution
                ? [
                    ...(delivery === "Mock" ? ["showcase"] : []),
                    "direct",
                    "mixed",
                    "costly",
                  ]
                : ["showcase", "mixed", "direct", "costly", "empty"]
              ).map((k) => (
                <option value={k} key={k}>
                  {names[k]}
                </option>
              ))}
            </select>
          </label>
        )}
        {institution ? (
          <>
            <fieldset className="permissions">
              <legend>Approved counterparties</legend>
              {["B", "C", "D", "E"].map((p) => (
                <label key={p}>
                  <input
                    type="checkbox"
                    checked={peers.includes(p)}
                    onChange={(e) => {
                      clear();
                      setPeers(
                        e.target.checked
                          ? [...peers, p]
                          : peers.filter((x) => x !== p),
                      );
                    }}
                  />
                  {p}
                </label>
              ))}
            </fieldset>
            <fieldset className="permissions">
              <legend>Allowed routes</legend>
              {["Institution", "Market Maker"].map((r) => (
                <label key={r}>
                  <input
                    type="checkbox"
                    checked={routes.includes(r)}
                    onChange={(e) => {
                      clear();
                      setRoutes(
                        e.target.checked
                          ? [...routes, r]
                          : routes.filter((x) => x !== r),
                      );
                    }}
                  />
                  {r}
                </label>
              ))}
            </fieldset>
            {!preorder && network !== "Mock" && (
              <>
                <label>
                  Final settlement
                  <select
                    value={delivery}
                    onChange={(e) => {
                      clear(false);
                      if (scenario === "showcase" && e.target.value !== "Mock")
                        setScenario("direct");
                      setDelivery(e.target.value);
                      if (e.target.value === "Mock") setExecutionCode("");
                    }}
                  >
                    <option>Mock</option>
                    <option
                      disabled={network === "HSK Testnet" && asset !== "USD"}
                    >
                      {network}
                    </option>
                  </select>
                </label>
                {delivery !== "Mock" && (
                  <label>
                    One-shot execution code
                    <input
                      type="password"
                      autoComplete="off"
                      value={executionCode}
                      onChange={(e) => setExecutionCode(e.target.value)}
                    />
                  </label>
                )}
              </>
            )}
            {!preorder && (
              <p>
                Synthetic prices. Local EVM settles with test tokens. Public
                testnet settlement supports USD/HKD test tokens and reveals
                final wallets and amounts.
              </p>
            )}
          </>
        ) : (
          <>
            <label>
              <input
                type="checkbox"
                checked={dex}
                onChange={(e) => {
                  clear();
                  setDex(e.target.checked);
                }}
              />{" "}
              Allow residual HSKSwap trade
            </label>
            {mode === "fork" && (
              <>
                <label>
                  Minimum savings · USDT
                  <input
                    value={minSaving}
                    onChange={(e) => setMinSaving(e.target.value)}
                  />
                </label>
                <label>
                  Maximum cost · USDT
                  <input
                    value={maxCost}
                    onChange={(e) => setMaxCost(e.target.value)}
                  />
                </label>
                <p>
                  Full fill · 1 hour expiry · chain 31337. Your wallet will
                  review allowances and signed terms.
                </p>
              </>
            )}
            <a href="#Demo%20Mode">Open signed order workspace ↗</a>
          </>
        )}
        <label>
          Order draft
          <input
            placeholder={
              "Sell " +
              (institution
                ? pair.defaultAmount +
                  " " +
                  asset +
                  " at " +
                  pair.limits.Sell +
                  " " +
                  quoteCurrency
                : "1,000 WHSK")
            }
            value={intent}
            onChange={(e) => setIntent(e.target.value)}
          />
        </label>
        <button className="outline" onClick={parseDraft}>
          Apply draft
        </button>
        {intentError && <p>{intentError}</p>}
        {result && (
          <dl>
            {Object.entries(result.details).map(([k, v]) => (
              <div key={k}>
                <dt>{k.replace(/([A-Z])/g, " $1")}</dt>
                <dd>{v == null ? "N/A" : String(v)}</dd>
              </div>
            ))}
          </dl>
        )}
        {!institution && <details className="review"><summary>AI order review</summary><AgentQuery /></details>}
      </dialog>
      </>}
    </main>
  );
}
