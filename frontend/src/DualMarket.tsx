import { OrderChat } from "./OrderChat";
import { preorderError } from "./preorderText";
import { useEffect, useRef, useState } from "react";
import { parseUnits } from "viem";
import { RetailPreorder, PreorderHistory } from "./Preorders";
import { InstitutionalTrading } from "./InstitutionalTrading";
import { HashKeySpot } from "./HashKeySpot";
import { InstitutionalOrderBook } from "./InstitutionalOrderBook";
import { InstitutionalPairPicker } from "./InstitutionalPairPicker";
import { api } from "./engine";
import { useWallet } from "./wallet";
import { httpUrl } from "./network";
import type { Manifest } from "./fork";
import type { SignedPrivateLimit } from "./privateOrder";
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
type EngineMode = "MOCK" | "FORK" | "READ_ONLY";
type Pair = {
  asset: string;
  currency: string;
  lotDecimals: number;
  defaultAmount: string;
  limits: Record<Side, string>;
} & (
  | { official?: false }
  | {
      official: true;
      quantityStep: string;
      priceTick: string;
      minQuantity: string;
      maxQuantity: string;
      minNotional: string;
      maxNotional: string;
      priceDecimals: number;
    }
);
const sides = ["Buy", "Sell"] as const;
const hskUsd = "HSK/USD";
const limitSubmissionKey = "hsk-institution-limit-submission";
const pairValue = ({ asset, currency }: Pick<Pair, "asset" | "currency">) =>
  `${asset}/${currency}`;
const spotPairs = [
  ["HSK", "USD"],
  ["BTC", "USD"],
  ["BTC", "HKD"],
  ["ETH", "USD"],
  ["ETH", "HKD"],
].map(([asset, currency]) => ({
  asset,
  currency,
  value: pairValue({ asset, currency }),
  label: `${asset} / ${currency}`,
}));

async function executionReceipt(path: string, signal: AbortSignal, token?: string) {
  const response = await fetch(path, {
    headers: token ? { Authorization: "Bearer " + token } : undefined,
    cache: "no-store",
    signal,
  });
  if (!response.headers.get("content-type")?.includes("application/json"))
    throw Error("Receipt service unavailable");
  const body = await response.json();
  if (response.status === 404 && (body.detail === "NO_SETTLEMENT" || body.detail === "NOT_FOUND"))
    return null;
  if (!response.ok) throw Error("Receipt service unavailable");
  return body as Result;
}

function recoverLimitSubmission(): SignedPrivateLimit | null {
  try {
    const saved = JSON.parse(sessionStorage.getItem(limitSubmissionKey) ?? "null");
    if (typeof saved?.token === "string" && /^[\w-]{32,64}$/.test(saved.token) &&
        typeof saved.ciphertext === "string" && /^[a-f0-9]{96,8192}$/.test(saved.ciphertext)) {
      return { token: saved.token, ciphertext: saved.ciphertext };
    }
  } catch {}
  return null;
}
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

function RouteCosts({ result }: { result: Result | null }) {
  if (!result) return null;
  const costs = result.traderCosts;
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
          {costs.benchmark != null && costs.benchmark > 0 && (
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
  const [institution, setInstitution] = useState(false);
  const [assistantHost, setAssistantHost] = useState<HTMLDivElement | null>(null);
  const marketWallet = useWallet();
  const [forkRpc, setForkRpc] = useState<string>();
  const [lastMarketOrder, setLastMarketOrder] = useState(() => sessionStorage.getItem("hsk-fork-last-order") || "");
  function trackMarketOrder(id: string) {
    sessionStorage.setItem("hsk-fork-last-order", id);
    setLastMarketOrder(id);
  }
  const [engineMode, setEngineMode] = useState<EngineMode | null>(null);
  const [engineCheck, setEngineCheck] = useState(0);
  const [engineUnavailable, setEngineUnavailable] = useState(false);
  const [institutionAccount, setInstitutionAccount] = useState(false);
  const readOnly = engineMode === "READ_ONLY";
  const mode = readOnly ? "live" : engineMode === "FORK" ? "fork" : "simulation";
  const [selectedPair, setSelectedPair] = useState(hskUsd);
  const [side, setSide] = useState<Side>("Sell"),
    [amount, setAmount] = useState("1000");
  const [retailPrices, setRetailPrices] =
    useState<Partial<Record<Side, string>>>({});
  const retailPrice =
    retailPrices[side] ?? (mode === "fork" && side === "Sell" ? "0.080" : "");
  const [price, setPrice] = useState("");
  const [dex, setDex] = useState(true);
  const [expiryHours, setExpiryHours] = useState("1");
  const [result, setResult] = useState<Result | null>(null),
    [status, setStatus] = useState(""),
    [error, setError] = useState("");
  const generation = useRef(0),
    busy = useRef(false);
  const [minSaving, setMinSaving] = useState("0.001"),
    [maxCost, setMaxCost] = useState("0.05");
  const [pending, setPending] = useState("");
  const [markets, setMarkets] = useState<Pair[]>([]);
  const [retailLimitSelected, setRetailLimitSelected] = useState<boolean>();
  const [accountOpen, setAccountOpen] = useState(false);
  const [bookOpen, setBookOpen] = useState(false);
  const pair = markets.find((market) => pairValue(market) === selectedPair);
  const activeSpot = spotPairs.find(({ value }) => value === selectedPair) ?? spotPairs[0];
  useEffect(() => {
    if (engineMode !== "FORK") return;
    const controller = new AbortController();
    api<Manifest>("/integration/fork", undefined, controller.signal).then((manifest) => {
      if (manifest.chainId !== 31337) return;
      const url = httpUrl(manifest.rpcUrl);
      if (url) setForkRpc(url);
      else if (Number.isInteger(manifest.rpcPort)) setForkRpc("http://127.0.0.1:" + manifest.rpcPort);
    }).catch(() => {});
    return () => controller.abort();
  }, [engineMode]);
  const retailPreorder = !readOnly && (retailLimitSelected ?? engineMode === "MOCK");
  const [placing, setPlacing] = useState(false);
  const [limitSubmission, setLimitSubmission] = useState(recoverLimitSubmission);
  const [bookRevision, setBookRevision] = useState(0);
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
  const receiptIds = useRef(receipts);
  const marketKey = institution ? "institution" : "retail";
  function refreshInstitutionalBook() {
    setBookRevision((previous) => previous + 1);
  }
  function remember(id: string, market: keyof typeof receipts = marketKey) {
    const previous = receiptIds.current;
    const ids = [id, ...previous[market].filter((item) => item !== id)];
    sessionStorage.setItem("hsk-preorders-" + market, JSON.stringify(ids));
    const next = { ...previous, [market]: ids };
    receiptIds.current = next;
    setReceipts(next);
    if (market === "institution") refreshInstitutionalBook();
  }
  const [receiptToken, setReceiptToken] = useState("");
  const [previousSettlement, setPreviousSettlement] = useState<Result | null>(null);
  const ticketBusy =
    placing || !!pending || !!receiptToken || status === "Searching";
  async function sendLimit(submission: SignedPrivateLimit) {
    const { submitPrivateLimit, LimitRejected } = await import("./privateOrder");
    sessionStorage.setItem(limitSubmissionKey, JSON.stringify(submission));
    setLimitSubmission(submission);
    try {
      await submitPrivateLimit(submission);
      remember(submission.token, "institution");
    } catch (error) {
      if (error instanceof LimitRejected) {
        sessionStorage.removeItem(limitSubmissionKey);
        setLimitSubmission(null);
      }
      throw error;
    }
    sessionStorage.removeItem(limitSubmissionKey);
    setLimitSubmission(null);
  }
  async function placePrivate() {
    if (busy.current) return;
    busy.current = true;
    setPlacing(true);
    setError("");
    try {
      if (limitSubmission) await sendLimit(limitSubmission);
      else await placeOrder();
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
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 8000);
    let active = true;
    api<{ mode: string }>("/agent/status", undefined, controller.signal)
      .then((result) => {
        if (!active) return;
        if (result.mode !== "MOCK" && result.mode !== "FORK" && result.mode !== "READ_ONLY")
          throw Error("Unknown execution mode");
        setEngineMode(result.mode);
        if (result.mode === "FORK") {
          void import("./forkOrder")
            .then(({ resumeFork }) => resumeFork())
            .then((id) => {
              if (!id) return;
              sessionStorage.setItem("hsk-fork-primary", id);
              trackMarketOrder(id);
              setPending(id);
              setStatus("Submitting");
            })
            .catch(() => {});
          const saved = sessionStorage.getItem("hsk-fork-primary");
          if (saved) {
            setPending(saved);
            setRetailLimitSelected(false);
            setStatus("Submitting");
          }
        }
      })
      .catch(() => {
        if (active) setEngineUnavailable(true);
      })
      .finally(() => clearTimeout(timeout));
    return () => {
      active = false;
      controller.abort();
      clearTimeout(timeout);
    };
  }, [engineCheck]);
  useEffect(() => {
    if (engineMode !== "MOCK" && engineMode !== "FORK") return;
    const controller = new AbortController();
    api<{ network: string; markets: Pair[] }>("/institutional/execution", undefined, controller.signal)
      .then((r) => {
        if (controller.signal.aborted) return;
        setMarkets(r.markets);
        const token = sessionStorage.getItem("hsk-private-receipt");
        if (token && r.network !== "Mock" && !sessionStorage.getItem("hsk-fork-primary")) {
          setInstitution(true);
          setReceiptToken(token);
        }
      })
      .catch(() => {});
    return () => controller.abort();
  }, [engineMode]);
  useEffect(() => {
    const controller = new AbortController();
    fetch("/institution-api/health", { cache: "no-store", signal: controller.signal })
      .then((response) => response.ok ? response.json() : null)
      .then((health) => {
        if (!controller.signal.aborted) setInstitutionAccount(health?.status === "ok");
      })
      .catch(() => {});
    return () => controller.abort();
  }, []);
  useEffect(() => {
    if (!receiptToken) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const r = await executionReceipt("/engine/institutional/settlement", controller.signal, receiptToken);
        if (controller.signal.aborted) return;
        if (!r) {
          sessionStorage.removeItem("hsk-private-receipt");
          setReceiptToken("");
          setStatus("Receipt unavailable");
          setError("The settlement service no longer has this receipt.");
          return;
        }
        setError("");
        if (r.status !== "Submitting") {
          setPreviousSettlement(r);
          sessionStorage.removeItem("hsk-private-receipt");
          setReceiptToken("");
          return;
        }
      } catch {
        if (!controller.signal.aborted) setError("Awaiting settlement receipt");
      }
      if (!controller.signal.aborted) timer = setTimeout(poll, 1000);
    }
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [receiptToken]);
  useEffect(() => {
    if (!pending) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const r = await executionReceipt("/engine/retail/orders/" + pending + "/result", controller.signal);
        if (controller.signal.aborted) return;
        if (!r) {
          sessionStorage.removeItem("hsk-fork-primary");
          setPending("");
          setStatus("Receipt unavailable");
          setError("The execution service no longer has this order.");
          return;
        }
        if (r.status !== "Submitting" && r.status !== "Pending") {
          sessionStorage.removeItem("hsk-fork-primary");
          setPending("");
          setResult(r);
          setStatus(r.status === "Failed" ? "Settlement failed" : r.status);
          setError(r.status === "Failed" ? "The local settlement did not confirm. Check the order result before trying again." : "");
          return;
        }
      } catch {
        if (!controller.signal.aborted) setError("Awaiting order reconciliation");
      }
      if (!controller.signal.aborted) timer = setTimeout(poll, 1000);
    };
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [pending]);
  const pairOptions = [
    ...spotPairs.filter(({ value }) =>
      readOnly || markets.some((market) => market.official && pairValue(market) === value),
    ),
    ...(readOnly
      ? []
      : markets.filter((market) => !market.official).map((market) => ({
        value: pairValue(market),
        label: `${market.asset} / ${market.currency}`,
        group: "Previous markets",
      }))),
  ];
  const marketStatus = mode === "live"
      ? "HashKey Chain · 177 · Quotes only"
      : mode === "fork"
        ? "HashKey Chain fork · 31337"
        : "Local order book";
  const nextBook = useRef(0);
  function clear(keepEstimate = true) {
    ++generation.current;
    nextBook.current = 0;
    const retain = keepEstimate && result != null;
    if (!retain) setResult(null);
    setStatus(retain ? "Previous result" : "");
    setError("");
  }
  function market(next: boolean) {
    if (institution === next) return;
    clear(false);
    setInstitution(next);
    setAmount(next ? (pair?.defaultAmount ?? "") : "1000");
    setSide(next ? "Buy" : "Sell");
    if (next) setPrice(pair?.limits.Buy ?? "");
    setDex(true);
  }
  function selectSide(nextSide: Side) {
    if (side === nextSide) return;
    clear(false);
    setSide(nextSide);
    if (institution) setPrice(pair?.limits[nextSide] ?? "");
  }
  function selectRetailOrderType(limit: boolean) {
    if (limit === retailPreorder || (limit && readOnly)) return;
    clear(false);
    setRetailLimitSelected(limit);
  }
  function selectInstitutionalPair(value: string) {
    const next = markets.find((market) => pairValue(market) === value);
    if (!readOnly && !next) return;
    clear(false);
    setSelectedPair(value);
    if (next) {
      if (next.asset !== pair?.asset) setAmount(next.defaultAmount);
      setPrice(next.limits[side]);
    }
  }
  async function placeOrder() {
    if (!pair || readOnly) throw Error("Order entry unavailable for this pair.");
    const { asset, currency, lotDecimals } = pair;
    const quantity = lotDecimals
      ? new RegExp(`^(0|[1-9][0-9]*)(\\.[0-9]{1,${lotDecimals}})?$`)
      : /^(0|[1-9][0-9]*)$/;
    if (amount.length > 32 || !quantity.test(amount) || Number(amount) <= 0) {
      const step = pair.official ? pair.quantityStep : (10 ** -lotDecimals).toFixed(lotDecimals);
      throw Error(`Enter a positive quantity in increments of ${step} ${asset}.`);
    }
    if (
      !/^\d+(\.\d{1,6})?$/.test(price) ||
      Number(price) <= 0 ||
      price.length > 24
    )
      throw Error("Enter a valid limit price.");
    const factor = 10n ** BigInt(lotDecimals);
    const lots = parseUnits(amount, lotDecimals);
    const priceDecimals = pair.official ? pair.priceDecimals : 6;
    const rawPrice = parseUnits(price, priceDecimals);
    if (pair.official) {
      if (lots < parseUnits(pair.minQuantity, lotDecimals) || lots > parseUnits(pair.maxQuantity, lotDecimals)) {
        throw Error(`Enter a quantity from ${pair.minQuantity} to ${pair.maxQuantity} ${asset}.`);
      }
      if (rawPrice % parseUnits(pair.priceTick, priceDecimals) !== 0n) {
        throw Error(`Enter a price in increments of ${pair.priceTick} ${currency}.`);
      }
      const orderValue = rawPrice * lots / factor;
      if (orderValue < parseUnits(pair.minNotional, priceDecimals) ||
          orderValue > parseUnits(pair.maxNotional, priceDecimals)) {
        throw Error(`Order value must be between ${pair.minNotional} and ${pair.maxNotional} ${currency}.`);
      }
    } else if (lots > 10_000_000n) {
      throw Error(`Enter no more than 10 million ${asset} lots.`);
    }
    const scaledPrice =
      (rawPrice + (!pair.official && side === "Sell" ? factor - 1n : 0n)) / factor;
    if (scaledPrice <= 0n || (!pair.official && scaledPrice > 10_000_000_000n))
      throw Error("Approved price is outside the supported range.");
    const { preparePrivateLimit } = await import("./privateOrder");
    await sendLimit(await preparePrivateLimit({
      asset, quoteCurrency: currency, side, qty: Number(lots),
      price: Number(scaledPrice), hours: Number(expiryHours),
    }));
  }
  async function run() {
    if (busy.current || pending || receiptToken) return;
    const id = ++generation.current;
    busy.current = true;
    if (mode !== "simulation") setResult(null);
    setError("");
    setStatus("Searching");
    try {
      if (amount.length > 32 || !/^(0|[1-9][0-9]{0,6})(\.[0-9]{1,18})?$/.test(amount) || Number(amount) <= 0)
        throw Error("Enter a positive WHSK quantity, up to 18 decimals.");
      if (mode === "fork" && !retailPrice.trim()) {
        throw Error(
          side === "Sell"
            ? "Enter a minimum sale price."
            : "Enter a maximum purchase price.",
        );
      }
      let r: Result;
      if (mode === "fork") {
        const { submitFork } = await import("./forkOrder");
        await submitFork(
          side,
          amount,
          retailPrice,
          minSaving,
          maxCost,
          dex,
          (id) => {
            sessionStorage.setItem("hsk-fork-primary", id);
            trackMarketOrder(id);
            setPending(id);
            setStatus("Submitting");
          },
        );
        return;
      } else if (mode === "live") {
        r = await api<Result>("/retail/live", { side, amount });
      } else {
        if (retailPrice && (!/^\d{1,10}(\.\d{1,18})?$/.test(retailPrice) || Number(retailPrice) <= 0))
          throw Error("Enter a positive limit price with up to 18 decimal places.");
        r = await api<Result>("/retail/preview", {
          mode, side, amount, scenario: "showcase", sample: nextBook.current,
          limitPrice: retailPrice || undefined, allowDex: dex,
        });
      }
      if (id === generation.current) {
        if (mode === "simulation")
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
            : e instanceof Error && e.name === "ForkWalletError" ? "Wallet setup required"
            : mode === "fork" ? "Order not submitted" : "Quote unavailable",
        );
        setError(e instanceof Error ? e.message : "Request failed");
      }
    } finally {
      busy.current = false;
    }
  }
  const title = "Total estimated net savings";
  const savings = result?.total;
  const txHash = result?.details.txHash;
  const counterValue = result?.details.net ?? result?.details.referenceNet;
  const currentCounter =
    result?.asset === "WHSK" &&
    result.side === side &&
    result.unit === "USDT" &&
    typeof counterValue === "number" &&
    Number.isFinite(counterValue) &&
    status !== "Previous result" &&
    status !== "Searching";

  const orderSide = (
    <div className="side-switch exchange-side" role="group" aria-label="Order side">
      {sides.map((option) => (
        <button
          key={option}
          type="button"
          aria-pressed={side === option}
          data-side={option.toLowerCase()}
          onClick={() => selectSide(option)}
        >
          {option}
        </button>
      ))}
    </div>
  );
  const quantityInput = (asset: string) => (
    <input
      aria-label={asset + " quantity"}
      autoComplete="off"
      inputMode="decimal"
      value={amount.replace(/^\d+/, (value) => value.replace(/\B(?=(\d{3})+(?!\d))/g, ","))}
      onChange={(e) => {
        clear();
        setAmount(e.target.value.replaceAll(",", ""));
      }}
    />
  );

  const institutionalAssistant = (
    <OrderChat context="institution" pair={selectedPair} orderToken={receipts.institution[0]}
          current={{amount, price, hours: expiryHours, side: side.toUpperCase()}}
          disabled={ticketBusy || !!limitSubmission} apply={(values) => {
          clear(false);
          if (typeof values.amount === "string") setAmount(values.amount);
          if (typeof values.price === "string") setPrice(values.price);
          if (typeof values.hours === "string") setExpiryHours(values.hours);
          if (values.side === "BUY" || values.side === "SELL") setSide(values.side === "BUY" ? "Buy" : "Sell");
        }} />
  );
  const marketNotice = error ? { status, detail: error }
    : marketWallet.error ? { status: "Wallet setup required", detail: marketWallet.error }
    : undefined;
  const marketAssistant = <OrderChat key="market" context="retail"
    current={{
      side: side.toUpperCase(), amount, price: retailPrice, allowDex: dex,
      ...(mode === "fork" ? { hours: "1", allowPartial: false, fee: maxCost, serviceFee: "0", saving: minSaving } : {}),
    }}
    walletAddress={marketWallet.account ?? undefined} orderId={pending || lastMarketOrder || undefined}
    notice={marketNotice} disabled={ticketBusy}
    applyFields={mode === "fork" ? ["side", "amount", "price", "allowDex", "fee", "saving"] : ["side", "amount", "price", "allowDex"]}
    apply={(values) => {
      clear(false);
      const nextSide = values.side === "BUY" ? "Buy" : values.side === "SELL" ? "Sell" : side;
      setSide(nextSide);
      if (typeof values.amount === "string") setAmount(values.amount);
      if (typeof values.price === "string") {
        const nextPrice = values.price;
        setRetailPrices((previous) => ({ ...previous, [nextSide]: nextPrice }));
      }
      if (typeof values.allowDex === "boolean") setDex(values.allowDex);
      if (typeof values.fee === "string") setMaxCost(values.fee);
      if (typeof values.saving === "string") setMinSaving(values.saving);
    }}
  />;

  const institutionalDesk = pair ? (
    <section className="panels exchange-panels simple-order-panels">
      <section className="trade-card" aria-label="Order entry">
        <header className="market-pair">
          <h1>{pair.asset} / {pair.currency}</h1>
          <span>Local orders</span>
        </header>
        <form onSubmit={(event) => {
          event.preventDefault();
          void placePrivate();
        }}>
          <fieldset className="order-fields" disabled={ticketBusy || !!limitSubmission}>
            {orderSide}
            <label className="order-rate">
              Quantity ({pair.asset})
              {quantityInput(pair.asset)}
            </label>
            <label className="order-rate">
              {side === "Sell" ? "Minimum sale price" : "Maximum purchase price"}{" "}
              · {pair.currency}/{pair.asset}
              <input
                required
                inputMode="decimal"
                autoComplete="off"
                value={price}
                onChange={(e) => {
                  clear();
                  setPrice(e.target.value);
                }}
              />
            </label>
            <details className="order-disclosure">
              <summary>Expiry</summary>
              <label className="order-rate">
                Expiry (hours)
                <input
                  type="number"
                  min="1"
                  step="1"
                  inputMode="numeric"
                  value={expiryHours}
                  onChange={(e) => setExpiryHours(e.target.value)}
                />
              </label>
            </details>
            <button className="trade-action market-action" data-side={side.toLowerCase()}>
              {placing ? "Placing…" : "Place order"}
            </button>
          </fieldset>
        </form>
      </section>
      <div className="institutional-book-stack">
        <PreorderHistory
          institution
          ids={receipts.institution}
          onInstitutionalOrderChange={refreshInstitutionalBook}
        />
        <details className="order-disclosure book-disclosure" open={bookOpen} onToggle={(e) => setBookOpen(e.currentTarget.open)}>
          <summary>Order book</summary>
          {bookOpen && <InstitutionalOrderBook
            key={selectedPair}
            asset={pair.asset}
            quoteCurrency={pair.currency}
            refreshKey={bookRevision}
          />}
        </details>
      </div>
    </section>
  ) : (
    <p className="error-msg" role="status">Order entry is unavailable for this pair.</p>
  );

  const retailDesk = retailPreorder ? (
    <section className="panels exchange-panels">
      <section className="trade-card" aria-label="Order entry">
        <header className="market-pair">
          <h1>WHSK / USDT</h1>
          <span>Limit order</span>
        </header>
        <RetailPreorder side={side} amount={amount} remember={remember}
          assistantHost={assistantHost} trackedOrderId={receipts.retail[0]} />
      </section>
      <PreorderHistory institution={false} ids={receipts.retail} />
    </section>
  ) : (
    <>
      <section className="panels exchange-panels">
        <section className="trade-card" aria-label="Order entry">
          <header className="market-pair">
            <h1>WHSK / USDT</h1>
            <span>Market execution</span>
          </header>
          <form onSubmit={(event) => {
            event.preventDefault();
            void run();
          }}>
            <fieldset className="order-fields" disabled={ticketBusy}>
              <div className="input-box trade-quantity">
                {orderSide}
                {quantityInput("WHSK")}
                <strong className="asset-symbol">WHSK</strong>
              </div>
              <div className="input-box counter">
                <span>
                  {status === "Confirmed" && currentCounter ? "Actual " : "Estimated "}
                  {side === "Sell" ? "proceeds" : "spend"}
                </span>
                <strong>{currentCounter ? fmt(counterValue) : "—"}</strong>
                <span className="quote-unit">USDT</span>
              </div>
              {mode !== "live" && (
                <>
                  <label className="order-rate">
                    {side === "Sell" ? "Minimum sale price" : "Maximum purchase price"} · USDT/WHSK
                    <input
                      inputMode="decimal"
                      autoComplete="off"
                      value={retailPrice}
                      onChange={(e) => {
                        clear();
                        const value = e.target.value;
                        setRetailPrices((previous) => ({ ...previous, [side]: value }));
                      }}
                    />
                  </label>
                  <details className="execution-controls">
                    <summary>Execution settings</summary>
                    {mode === "fork" && (
                      <div className="control-grid">
                        <label>
                          Minimum savings (USDT)
                          <input inputMode="decimal" value={minSaving} onChange={(e) => {
                            clear();
                            setMinSaving(e.target.value);
                          }} />
                        </label>
                        <label>
                          Maximum cost (USDT)
                          <input inputMode="decimal" value={maxCost} onChange={(e) => {
                            clear();
                            setMaxCost(e.target.value);
                          }} />
                        </label>
                      </div>
                    )}
                    <label className="route-permissions">
                      <input type="checkbox" checked={dex} onChange={(e) => {
                        clear();
                        setDex(e.target.checked);
                      }} />
                      Allow residual HSKSwap trade
                    </label>
                  </details>
                </>
              )}
              <button className="trade-action market-action" data-side={side.toLowerCase()}>
                {mode === "fork" ? (ticketBusy ? "Confirming…" : "Order")
                  : status === "Searching" ? "Searching…" : mode === "live" ? "Get Live Quote" : "Get quote"}
              </button>
            </fieldset>
          </form>
          {mode === "fork" && <details className="order-disclosure fork-wallet-setup">
            <summary>Local wallet setup</summary>
            <p>Chain 31337{forkRpc ? " · RPC " + forkRpc : ""}</p>
            <button className="outline" type="button" onClick={() => void marketWallet.toggle()}>
              {marketWallet.account ? "Disconnect wallet" : "Connect wallet"}
            </button>
            {marketWallet.error && <p role="alert">{marketWallet.error}</p>}
          </details>}
        </section>
        <section className="result-card" aria-label="Trade result" aria-live="polite">
          <h2>
            {savings != null && (status === "Previous result" || status === "Searching")
              ? "Previous Net Savings Estimate"
              : title}
          </h2>
          <div className="saving-value">
            <div className={"saving " + (Number(savings) > 0 ? "positive" : "")}>
              {!result && !error ? "—" : gain(savings)}
            </div>
            <span>{result?.unit ?? "USDT"}</span>
          </div>
          <RouteCosts result={result} />
          <h2>{result?.details.referenceOnly ? "Original route estimate" : "Execution Route"}</h2>
          {result?.details.referenceNet != null && (
            <small>
              {side === "Sell" ? "Estimated proceeds" : "Estimated spend"} ·{" "}
              {fmt(Number(result.details.referenceNet))} {result.unit}
              {result.details.referenceOnly ? " · Quote only" : ""}
            </small>
          )}
          <Route result={result} />
          {typeof txHash === "string" && result && (
            <dl className="receipt-fields">
              <dt>Transaction hash</dt>
              <dd><code>{txHash}</code></dd>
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
      </section>
    </>
  );
  if (!engineMode) {
    return (
      <main className="workspace" lang="en">
        <section className="result-card">
          <h1>HSK Dual-Market</h1>
          {engineUnavailable ? (
            <>
              <p role="alert">The execution service is unavailable.</p>
              <button type="button" className="outline" onClick={() => {
                setEngineUnavailable(false);
                setEngineCheck((attempt) => attempt + 1);
              }}>Retry connection</button>
            </>
          ) : (
            <p role="status">Connecting to the execution service…</p>
          )}
        </section>
      </main>
    );
  }
  return (
    <main className={readOnly ? "workspace" : "workspace has-order-assistant"} lang="en">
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
      {institution ? (
        <div className="ticket-toolbar">
          {pairOptions.length > 0 && (
          <InstitutionalPairPicker
            value={readOnly ? activeSpot.value : selectedPair}
            options={pairOptions}
            onChange={selectInstitutionalPair}
            disabled={ticketBusy}
          />
          )}
          {institutionAccount && (
            <button type="button" className="outline" aria-expanded={accountOpen} onClick={() => setAccountOpen((open) => !open)}>
              Account
            </button>
          )}
        </div>
      ) : (
        <div className="retail-order-tabs" role="group" aria-label="Order type">
          <button type="button" disabled={ticketBusy} aria-pressed={!retailPreorder} onClick={() => selectRetailOrderType(false)}>
            Market
          </button>
          <button type="button" disabled={ticketBusy || readOnly} aria-pressed={retailPreorder} onClick={() => selectRetailOrderType(true)}>
            Limit
          </button>
        </div>
      )}
      {limitSubmission && !readOnly && (
        <div className="limit-submission" role="status">
          {placing ? "Confirming limit order…" : "A limit order is awaiting confirmation."}
          {!placing && (
            <button type="button" className="outline" disabled={ticketBusy} onClick={() => void placePrivate()}>
              Retry limit order
            </button>
          )}
        </div>
      )}
      <div className="trading-workspace">
        <div className="trading-workspace-content">
      <div className="inst-view" hidden={!institution}>
        <InstitutionalTrading showAccount={institutionAccount && accountOpen}>
          {institution && (readOnly ? (
            <HashKeySpot asset={activeSpot.asset} quoteCurrency={activeSpot.currency} side={side} onSideChange={selectSide} />
          ) : institutionalDesk)}
        </InstitutionalTrading>
      </div>
      {institution && (receiptToken || previousSettlement) && (
        <p role="status" className="settlement-summary">
          {receiptToken ? "Checking previous settlement…" : `Previous settlement · ${previousSettlement?.status}`}
        </p>
      )}
      {!institution && (
        <>
          {retailDesk}
          <footer>
            <span>{marketStatus}</span>
            <span className="foot-actions" role="status" aria-label="Execution status">
              {status === "Confirmed" ? "✓ Confirmed" : status}
            </span>
          </footer>
        </>
      )}
      {error && <p className="error-msg" role="alert">{error.slice(0, 180)}</p>}
        </div>
        <div className="order-assistant-slot" ref={setAssistantHost}>
          {!readOnly && (institution ? institutionalAssistant : !retailPreorder && marketAssistant)}
        </div>
      </div>
    </main>
  );
}
