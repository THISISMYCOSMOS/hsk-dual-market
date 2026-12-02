import { useEffect, useRef, useState } from "react";
import { api } from "./engine";
import "./hashkey-spot.css";

type Side = "Buy" | "Sell";
type SpotMarket = {
  asset: string;
  currency: string;
  professionalOnly?: boolean;
  timestamp: number;
};
type Estimate = {
  side: Side;
  quantity: string;
  filledQuantity: string;
  remainingQuantity: string;
  grossAmount: string;
  averagePrice: string | null;
  status: "FULL" | "PARTIAL" | "NO_FILL";
  timestamp: number;
};
type QuoteResult = {
  side: Side;
  estimate?: Estimate;
  error?: string;
};

const estimateStatuses = {
  FULL: "Full quantity available",
  PARTIAL: "Partial quantity available",
  NO_FILL: "No matching liquidity",
} as const;
const utcTime = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "short",
  timeStyle: "medium",
  timeZone: "UTC",
});
const decimalText = /^[0-9]{1,18}(\.[0-9]{1,18})?$/;

function formatAmount(value: string) {
  const [integer, fraction] = value.split(".");
  return (
    integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",") +
    (fraction ? "." + fraction : "")
  );
}

function estimateError(error: unknown) {
  if (error instanceof Error) {
    const validation = /^Execution API 422 · (.+)$/.exec(error.message);
    if (validation) {
      try {
        const response = JSON.parse(validation[1]);
        if (typeof response.detail === "string") return response.detail;
      } catch {}
      return "Check the quantity and price against the trading rules.";
    }
  }
  return "Quote unavailable. Try again.";
}

function SnapshotTime({ timestamp }: { timestamp: number }) {
  const time = new Date(timestamp);
  return <time dateTime={time.toISOString()}>{utcTime.format(time)} UTC</time>;
}

export function HashKeySpot({
  asset = "HSK",
  quoteCurrency = "USD",
  side,
  onSideChange,
}: {
  asset?: string;
  quoteCurrency?: string;
  side?: Side;
  onSideChange?: (side: Side) => void;
}) {
  return (
    <SpotTicket
      key={`${asset}/${quoteCurrency}`}
      asset={asset}
      quoteCurrency={quoteCurrency}
      side={side}
      onSideChange={onSideChange}
    />
  );
}

function SpotTicket({
  asset,
  quoteCurrency,
  side: selectedSide,
  onSideChange,
}: {
  asset: string;
  quoteCurrency: string;
  side?: Side;
  onSideChange?: (side: Side) => void;
}) {
  const marketPath =
    asset === "HSK" && quoteCurrency === "USD"
      ? "/institutional/hsk-usd"
      : `/institutional/spot/${asset}${quoteCurrency}`;
  const quantityLabel = `${asset} quantity`;
  const priceUnit = `${quoteCurrency}/${asset}`;
  const [localSide, setLocalSide] = useState<Side>("Buy");
  const side = selectedSide ?? localSide;
  const [quantity, setQuantity] = useState("");
  const [market, setMarket] = useState<SpotMarket | null>(null);
  const [marketUnavailable, setMarketUnavailable] = useState(false);
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const [quote, setQuote] = useState<QuoteResult | null>(null);
  const pending = useRef<AbortController>(null);

  useEffect(() => {
    const request = new AbortController();
    api<SpotMarket>(marketPath, undefined, request.signal)
      .then((data) => {
        if (
          data.asset !== asset ||
          data.currency !== quoteCurrency ||
          !Number.isFinite(data.timestamp)
        )
          throw Error("Invalid market data response");
        if (!request.signal.aborted) setMarket(data);
      })
      .catch(() => {
        if (!request.signal.aborted) setMarketUnavailable(true);
      });
    return () => request.abort();
  }, [asset, quoteCurrency, marketPath, revision]);

  useEffect(() => {
    setQuote(null);
    return () => pending.current?.abort();
  }, [side]);

  async function estimateOrder() {
    if (!market || pending.current) return;
    const orderQuantity = quantity.trim();
    if (!decimalText.test(orderQuantity) || Number(orderQuantity) <= 0) {
      setQuote({
        side,
        error: `Enter a positive ${asset} quantity with up to 18 decimal places.`,
      });
      return;
    }
    const request = new AbortController();
    pending.current = request;
    setBusy(true);
    setQuote(null);
    try {
      const estimate = await api<Estimate>(
        marketPath + "/quote",
        {
          side,
          quantity: orderQuantity,
        },
        request.signal,
      );
      if (!request.signal.aborted) setQuote({ side, estimate });
    } catch (error) {
      if (request.signal.aborted) return;
      if (
        error instanceof Error &&
        /^Execution API 5\d\d\b/.test(error.message)
      ) {
        setMarket(null);
        setMarketUnavailable(true);
      } else {
        setQuote({ side, error: estimateError(error) });
      }
    } finally {
      pending.current = null;
      setBusy(false);
    }
  }

  const current = quote?.side === side ? quote : null;
  const estimate = current?.estimate;
  const professionalOnly = market?.professionalOnly ?? asset === "HSK";

  return (
    <div className="exchange-panels hashkey-spot">
      <section className="trade-card" aria-label="Order entry">
        <header className="market-pair">
          <div>
            <h1>
              {asset} / {quoteCurrency}
            </h1>
            <span className="spot-venue">Hong Kong spot · Quotes only</span>
          </div>
          <div className="spot-eligibility">
            <strong>HashKey Exchange</strong>
            {professionalOnly && <span>Professional investors only</span>}
          </div>
        </header>
        <form
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            void estimateOrder();
          }}
        >
          <fieldset className="order-fields" disabled={busy}>
            <div className="input-box spot-quantity">
              <div
                className="side-switch exchange-side"
                role="group"
                aria-label="Order side"
              >
                {(["Buy", "Sell"] as const).map((option) => (
                  <button
                    key={option}
                    type="button"
                    data-side={option.toLowerCase()}
                    aria-pressed={option === side}
                    onClick={() => {
                      setLocalSide(option);
                      onSideChange?.(option);
                      setQuote(null);
                    }}
                  >
                    {option}
                  </button>
                ))}
              </div>
              <label className="spot-amount">
                {quantityLabel}
                <input
                  aria-label={quantityLabel}
                  required
                  inputMode="decimal"
                  autoComplete="off"
                  placeholder="Enter quantity"
                  maxLength={37}
                  value={quantity}
                  onChange={(event) => {
                    setQuantity(event.target.value);
                    setQuote(null);
                  }}
                />
              </label>
            </div>
            <button
              type="submit"
              data-side={side.toLowerCase()}
              className="trade-action market-action"
              disabled={!market || busy}
            >
              {busy ? "Calculating quote…" : "Get quote"}
            </button>
          </fieldset>
        </form>
        {!market && !marketUnavailable && (
          <p className="spot-muted" role="status">Loading market data…</p>
        )}
        {marketUnavailable && (
          <div className="spot-retry">
            <p className="error-msg" role="alert">Market data unavailable.</p>
            <button
              className="outline"
              type="button"
              onClick={() => {
                setMarketUnavailable(false);
                setRevision((n) => n + 1);
              }}
            >
              Retry market data
            </button>
          </div>
        )}
        {current?.error && (
          <p className="error-msg" role="alert">
            {current.error}
          </p>
        )}
        <div aria-live="polite">
          {estimate && (
            <section className="spot-estimate" aria-label="Trade result">
              <h2>Market estimate</h2>
              <p className="spot-status">
                {estimateStatuses[estimate.status]}
              </p>
              <dl className="spot-quote-values">
                <div>
                  <dt>
                    {estimate.side === "Buy"
                      ? "Estimated spend"
                      : "Estimated proceeds"}
                  </dt>
                  <dd>
                    {formatAmount(estimate.grossAmount)} {quoteCurrency}
                  </dd>
                </div>
                <div>
                  <dt>Average price</dt>
                  <dd>
                    {estimate.averagePrice == null
                      ? "—"
                      : `${formatAmount(estimate.averagePrice)} ${priceUnit}`}
                  </dd>
                </div>
                <div>
                  <dt>Quoted quantity</dt>
                  <dd>
                    {formatAmount(estimate.filledQuantity)} /{" "}
                    {formatAmount(estimate.quantity)} {asset}
                  </dd>
                </div>
                <div>
                  <dt>Remaining quantity</dt>
                  <dd>
                    {formatAmount(estimate.remainingQuantity)} {asset}
                  </dd>
                </div>
              </dl>
              <p className="spot-muted">
                <SnapshotTime timestamp={estimate.timestamp} /> · Before venue
                fees
              </p>
            </section>
          )}
        </div>
      </section>
    </div>
  );
}
