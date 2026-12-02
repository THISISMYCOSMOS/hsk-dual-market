import { useState, useRef } from "react";
import {
  decimals,
  display,
  quote,
  token,
  units,
  network,
  type Kind,
  type Side,
  type Quote,
} from "./network";
import { Tag } from "./evidence";
import { message } from "./wallet";

export function Trade() {
  const [side, setSide] = useState<Side>("SELL"),
    [kind, setKind] = useState<Kind>("EXACT_IN");
  const [amount, setAmount] = useState("1000"),
    [price, setPrice] = useState("0.081");
  const [mode, setMode] = useState("Standing order"),
    [priority, setPriority] = useState("Prioritize savings");
  const [expiry, setExpiry] = useState("24"),
    [fee, setFee] = useState("0"),
    [saving, setSaving] = useState("0.01");
  const [partial, setPartial] = useState(true),
    [residual, setResidual] = useState(false);
  const [result, setResult] = useState<(Quote & { withinLimit: boolean }) | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [review, setReview] = useState(false);
  const generation = useRef(0);
  function invalidate() {
    generation.current++;
    setResult(null);
    setError("");
    setBusy(false);
    setReview(false);
  }
  const fixedToken =
    (side === "SELL") === (kind === "EXACT_IN") ? "WHSK" : "USDT";
  async function lookup() {
    invalidate();
    const id = generation.current;
    try {
      const rate = units(price, 18);
      if (
        !rate ||
        !/^[1-9]\d*$/.test(expiry) ||
        Number(expiry) > 8760
      )
        throw Error("Enter a positive price and an expiry between 1 and 8,760 hours.");
      units(fee, 6);
      units(saving, 6);
      if (!units(amount, fixedToken === "WHSK" ? 18 : 6)) {
        throw Error("Quantity must be positive.");
      }
      setBusy(true);
      const value = await quote(side, kind, amount);
      if (id !== generation.current) return;
      const selling = side === "SELL";
      const whsk = BigInt(selling ? value.amountIn : value.amountOut);
      const usdt = BigInt(selling ? value.amountOut : value.amountIn);
      const limitValue = whsk * rate;
      const quoteValue = usdt * 10n ** 30n;
      setResult({
        ...value,
        withinLimit: selling ? quoteValue >= limitValue : quoteValue <= limitValue,
      });
    } catch (e) {
      if (id === generation.current) setError(message(e));
    } finally {
      if (id === generation.current) setBusy(false);
    }
  }
  return (
    <div className="tradegrid">
      <section className="panel">
        <div className="section-head">
          <div>
            <small>ORDER ENTRY</small>
            <h2>Order terms</h2>
          </div>
          <Tag>READ_ONLY</Tag>
        </div>
        <form
          onChange={invalidate}
          onSubmit={(e) => {
            e.preventDefault();
            void lookup();
          }}
        >
          <div className="seg">
            {(["SELL", "BUY"] as const).map((s) => (
              <button
                type="button"
                key={s}
                className={s === side ? "on" : ""}
                aria-pressed={s === side}
                onClick={() => {
                  if (s === side) return;
                  invalidate();
                  setSide(s);
                  setPrice("");
                }}
              >
                {s === "SELL" ? "Sell" : "Buy"} WHSK
              </button>
            ))}
          </div>
          <div className="fields">
            <label>
              Order timing
              <select value={mode} onChange={(e) => setMode(e.target.value)}>
                <option>Standing order</option>
                <option>Immediate order</option>
              </select>
            </label>
            <label>
              Quantity type
              <select
                value={kind}
                onChange={(e) => setKind(e.target.value as Kind)}
              >
                <option value="EXACT_IN">EXACT_IN · fixed input</option>
                <option value="EXACT_OUT">EXACT_OUT · fixed output</option>
              </select>
            </label>
            <label>
              Fixed quantity ({fixedToken})
              <input
                value={amount}
                inputMode="decimal"
                onChange={(e) => setAmount(e.target.value)}
                required
              />
            </label>
            <label>
              {side === "SELL" ? "Minimum sale price" : "Maximum purchase price"}
              {" · USDT/WHSK"}
              <input
                value={price}
                onChange={(e) => setPrice(e.target.value)}
                inputMode="decimal"
                required
              />
            </label>
            <label>
              Expiry (hours)
              <input
                value={expiry}
                onChange={(e) => setExpiry(e.target.value)}
                required
              />
            </label>
            <label>
              Priority
              <select
                value={priority}
                onChange={(e) => setPriority(e.target.value)}
              >
                <option>Prioritize savings</option>
                <option>Prioritize speed</option>
              </select>
            </label>
            <label>
              Maximum fee (USDT)
              <input
                value={fee}
                onChange={(e) => setFee(e.target.value)}
                required
              />
            </label>
            <label>
              Minimum savings (USDT)
              <input
                value={saving}
                onChange={(e) => setSaving(e.target.value)}
                required
              />
            </label>
          </div>
          <div className="checks">
            {[
              [partial, setPartial, "Partial fills"],
              [residual, setResidual, "Route remainder to DEX"],
            ].map((item) => {
              const [value, set, label] = item as [
                boolean,
                (value: boolean) => void,
                string,
              ];
              return (
                <label key={label}>
                  <input
                    type="checkbox"
                    checked={value}
                    onChange={(e) => set(e.target.checked)}
                  />
                  {label}
                </label>
              );
            })}
          </div>
          <button className="primary" disabled={busy}>
            {busy ? "Checking block…" : "Get live DEX quote"}
          </button>
        </form>
        {error && (
          <p role="alert" className="error">
            Quote unavailable · {error}
          </p>
        )}
      </section>
      <section className="panel">
        <div className="section-head">
          <div>
            <small>EXECUTION PREVIEW</small>
            <h2>Pre-trade review</h2>
          </div>
          <Tag>{result ? "OBSERVED_MAINNET" : "UNVERIFIED"}</Tag>
        </div>
        <dl>
          <dt>Reference route</dt>
          <dd>HSKSwap V3 · 0.30%</dd>
          <dt>Input amount</dt>
          <dd>
            {result
              ? display(result.amountIn, decimals(result.tokenIn)) +
                " " +
                token(result.tokenIn)
              : "Awaiting quote"}
          </dd>
          <dt>Output amount</dt>
          <dd>
            {result
              ? display(result.amountOut, decimals(result.tokenOut)) +
                " " +
                token(result.tokenOut)
              : "Awaiting quote"}
          </dd>
          <dt>Reference block</dt>
          <dd>
            {result ? (
              <a
                href={"https://hsk.blockscout.com/block/" + result.hash}
                target="_blank"
                rel="noreferrer"
              >
                {result.block} ↗
              </a>
            ) : (
              "Awaiting quote"
            )}
          </dd>
          <dt>Quote time</dt>
          <dd>{result?.at || "Awaiting quote"}</dd>
          <dt>Actual gas / net savings</dt>
          <dd>Not measured</dd>
        </dl>
        <p>
          The quote includes pool fees and price impact. Token approvals require gas. Off-chain signatures are gas-free.
        </p>
        {result && !result.withinLimit && (
          <p role="status">
            {side === "SELL"
              ? "DEX quote is below the minimum sale price."
              : "DEX quote is above the maximum purchase price."}
          </p>
        )}
        <button disabled={!result?.withinLimit} onClick={() => setReview(true)}>
          Review final terms
        </button>
        {review && result && (
          <div className="review">
            <strong>
              {mode} · {side} · {kind}
            </strong>
            <p>
              {amount} {fixedToken} · {price} USDT/WHSK · {expiry}h ·{" "}
              {priority}
            </p>
            <p>
              Partial fills {partial ? "Allowed" : "Blocked"} / route remainder to DEX{" "}
              {residual ? "Allowed" : "Blocked"}
            </p>
            <p>
              Fee ≤ {fee} USDT · savings ≥ {saving} USDT
            </p>
            <p>Mainnet read-only · order unsubmitted</p>
          </div>
        )}
        <div className="panel-foot">Chain {network.chain} · WHSK / USDT</div>
      </section>
    </div>
  );
}
