import { useState, useRef, useEffect } from "react";
import type { Address, PrivateKeyAccount } from "viem";
import {
  api,
  composeOrder,
  signLocal,
  type LocalOrder as Order,
  type Terms,
} from "./engine";
import { approveFork, forkReview, signFork, type ForkReview } from "./fork";
import { display } from "./network";
import { message } from "./wallet";
import { preorderError, preorderExpiry } from "./preorderText";
import { Tag } from "./evidence";
const initial: Terms = {
  side: "SELL",
  amount: "1000",
  price: "0.080",
  hours: "24",
  timing: "LIMIT",
  allowPartial: false,
  allowDex: false,
  allowFallback: false,
  priority: "SAVINGS",
  fee: "0.02",
  saving: "0.01",
  serviceFee: "0",
  allowAutoExecution: true,
};
interface Intent {
  side: Terms["side"] | null;
  whskAmount: string | null;
  price: string | null;
  priceRelation: string | null;
  hours: string | null;
  allowPartial: boolean | null;
  requiresConfirmation: boolean;
  llmCalls: number;
}
export function LocalOrderForm({
  account,
  chain,
  preorder,
  demoSigner,
  onRegistered,
}: {
  account: Address | null;
  chain: number | null;
  demoSigner?: PrivateKeyAccount;
  onRegistered?: (id: string) => void;
  preorder?: Pick<Terms, "side" | "amount">;
}) {
  const [terms, setTerms] = useState<Terms>(() => ({
      ...initial,
      ...preorder,
    })),
    [text, setText] = useState(""),
    [intent, setIntent] = useState<Intent | null>(null);
  const [draft, setDraft] = useState<Order | null>(null),
    [status, setStatus] = useState(""),
    [error, setError] = useState("");
  const [fork, setFork] = useState<ForkReview | null>(null),
    [mode, setMode] = useState("UNVERIFIED");
  useEffect(() => {
    let active = true;
    api<{ mode: string }>("/agent/status")
      .then((v) => {
        if (active) setMode(v.mode);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);
  const [working, setWorking] = useState(false),
    lock = useRef(false);
  function update<K extends keyof Terms>(key: K, value: Terms[K]) {
    setTerms((prev) => ({ ...prev, [key]: value }));
    setDraft(null);
    setStatus("");
    setError("");
  }
  async function request(action: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setWorking(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(preorder ? preorderError(message(e)) : message(e));
    } finally {
      lock.current = false;
      setWorking(false);
    }
  }
  const isPreorder = !!preorder;
  useEffect(() => {
    if (isPreorder) {
      setDraft(null);
      setFork(null);
      setStatus("");
    }
  }, [account, chain, isPreorder]);
  async function preview() {
    if (!account || chain !== 31337)
      throw Error(
        "Connect a wallet on local chain 31337.",
      );
    const service = await api<{ mode: string; broadcastEnabled: boolean }>(
      "/agent/status",
    );
    if (!(
      (service.mode === "MOCK" && !service.broadcastEnabled) ||
      (service.mode === "FORK" && service.broadcastEnabled)
    ))
      throw Error(
        "Connect to a local mock or fork service.",
      );
    if (demoSigner && service.mode !== "MOCK")
      throw Error("Demo signing requires MOCK mode.");
    const order = composeOrder(terms, account);
    setFork(service.mode === "FORK" ? await forkReview(order) : null);
    setMode(service.mode);
    setDraft(order);
    setStatus("");
  }
  async function submit() {
    if (
      !draft ||
      !account ||
      chain !== 31337 ||
      draft.maker !== account ||
      BigInt(draft.expiry) <= BigInt(Math.floor(Date.now() / 1000))
    )
      throw Error(
        "Check your account, network and order expiry.",
      );
    const { signature, digest } = await signLocal(account, draft, demoSigner);
    const settlementSignature = fork ? await signFork(draft, fork) : undefined;
    const result = await api<{ orderId: string; status: string }>("/orders", {
      order: draft,
      signature,
      settlementSignature,
    });
    if (result.orderId !== digest)
      throw Error(
        "Order ID mismatch. Check your order history before retrying.",
      );
    onRegistered?.(result.orderId);
    setStatus(preorder ? "Order submitted." : "Registered · " + result.orderId);
    setDraft(null);
  }
  const number = (
    key: "amount" | "price" | "hours" | "fee" | "saving" | "serviceFee",
    label: string,
  ) => (
    <label>
      {label}
      <input
        inputMode="decimal"
        value={terms[key]}
        onChange={(e) => update(key, e.target.value)}
      />
    </label>
  );
  const advancedFields = (
    <>
      <div className="fields">
        <label><input type="checkbox" checked={terms.allowAutoExecution} onChange={e => update("allowAutoExecution", e.target.checked)} />{"Allow automatic execution"}</label>
        {number("serviceFee", "Maximum service fee (USDT)")}
        {number("fee", "Maximum cost (USDT)")}
        {number(
          "saving",
          "Minimum savings (USDT)",
        )}
      </div>
      <div className="checks">
        {(
          [
            ["allowPartial", "Allow partial fills"],
            [
              "allowDex",
              "Route remaining quantity to DEX",
            ],
          ] as const
        ).map(([key, label]) => (
          <label key={key}>
            <input
              type="checkbox"
              checked={terms[key]}
              onChange={(e) => update(key, e.target.checked)}
            />
            {label}
          </label>
        ))}
      </div>
    </>
  );
  return (
    <section className="panel">
      {!preorder && (
        <>
          <div className="section-head">
            <h2>Signed local order</h2>
            <Tag>
              {mode === "FORK"
                ? "FORK_SIMULATION"
                : mode === "MOCK"
                  ? "SYNTHETIC"
                  : mode}{" "}
              · 31337
            </Tag>
          </div>
          <p>
            The order is recorded in the local order book after signing.{" "}
            {mode === "FORK"
              ? "Fork execution requires separate policy and settlement signatures. Cost bounds are simulated."
              : "The mock ledger uses simulated balances."}
          </p>
        </>
      )}
      <fieldset disabled={working} style={{ border: 0, padding: 0, margin: 0 }}>
        {!preorder && (
          <>
            <label>
              Draft an order
              <textarea
                value={text}
                onChange={(e) => {
                  setText(e.target.value);
                  setIntent(null);
                }}
                placeholder="Sell 1,000 WHSK at 0.081 USDT or higher."
              />
            </label>
            <button
              disabled={!text.trim()}
              onClick={() =>
                void request(async () => {
                  const parsed = await api<Intent>("/agent/intent", { text });
                  const relation = parsed.priceRelation;
                  setIntent({...parsed, priceRelation: relation === "이상" ? "or higher" : relation === "이하" ? "or lower" : relation});
                })
              }
            >
              Extract terms
            </button>
            {intent && (
              <div className="review">
                <p>
                  {[
                    intent.side,
                    intent.whskAmount && intent.whskAmount + " WHSK",
                    intent.price &&
                      intent.price + " USDT " + intent.priceRelation,
                    intent.hours && intent.hours + " hours",
                    intent.allowPartial && "Allow partial fills",
                  ]
                    .filter(Boolean)
                    .join(" · ") || "No terms recognized"}{" "}
                  · Rule parser · Model calls {intent.llmCalls}
                </p>
                <button
                  onClick={() => {
                    const side = intent.side || terms.side;
                    if (
                      intent.price &&
                      ((side === "SELL" && intent.priceRelation !== "or higher") ||
                        (side === "BUY" && intent.priceRelation !== "or lower"))
                    ) {
                      setError(
                        "The price limit is incompatible with the order side.",
                      );
                      return;
                    }
                    setTerms({
                      ...terms,
                      side,
                      amount: intent.whskAmount || terms.amount,
                      price: intent.price || terms.price,
                      hours: intent.hours || terms.hours,
                      allowPartial: intent.allowPartial ?? terms.allowPartial,
                    });
                    setDraft(null);
                    setIntent(null);
                    setStatus("");
                  }}
                >
                  Apply terms
                </button>
              </div>
            )}
          </>
        )}
        <div className="fields" style={{ marginTop: 15 }}>
          <label>
            {"Side"}
            <select
              value={terms.side}
              onChange={(e) => update("side", e.target.value as Terms["side"])}
            >
              <option value="SELL">{"Sell"}</option>
              <option value="BUY">{"Buy"}</option>
            </select>
          </label>
          {!preorder && (
            <label>
              Time in force
              <select
                value={terms.timing}
                onChange={(e) =>
                  update("timing", e.target.value as Terms["timing"])
                }
              >
                <option value="LIMIT">Standing order</option>
                <option value="IMMEDIATE">Immediate order</option>
              </select>
            </label>
          )}
          {number("amount", "Quantity (WHSK)")}
          {number(
            "price",
            "Limit price (USDT/WHSK)",
          )}
          {number("hours", "Expiry (hours)")}
        </div>
        {preorder ? (
          <details className="preorder-advanced">
            <summary>Execution settings</summary>
            {advancedFields}
          </details>
        ) : (
          advancedFields
        )}
        <button onClick={() => void request(preview)}>
          {"Review order"}
        </button>
        {draft && (
          <div className="review">
            <strong>
              {preorder && (draft.kind === "EXACT_IN" ? "Sell " : "Buy ")}
              {display(draft.fixedAmount, 18)} WHSK ·{" "}
              {!preorder && draft.kind + " · "}
              {draft.kind === "EXACT_IN"
                ? "Receive at least"
                : "Pay at most"}{" "}
              {display(draft.limitAmount)} USDT
            </strong>
            <p>
              {preorder
                ? "Expires " + preorderExpiry(Number(draft.expiry))
                : `Expiry ${new Date(Number(draft.expiry) * 1000).toISOString()} · ${draft.priority} · ${draft.timing}`}
            </p>
            <details>
              <summary>{"Signing details"}</summary>
              <pre>{JSON.stringify(draft, null, 2)}</pre>
            </details>
            {fork && (
              <>
                <p>
                  {"Settlement contract"}{" "}
                  {fork.manifest.contract}
                  {!preorder && " · Approve the signed spending limit"}
                </p>
                <p>
                  {"Balance"}{" "}
                  {display(
                    fork.balance.toString(),
                    draft.kind === "EXACT_IN" ? 18 : 6,
                  )}{" "}
                  / {"Allowance"}{" "}
                  {display(
                    fork.allowance.toString(),
                    draft.kind === "EXACT_IN" ? 18 : 6,
                  )}{" "}
                  {draft.kind === "EXACT_IN" ? "WHSK" : "USDT"}
                </p>
                <details>
                  <summary>
                    {"Settlement terms"}
                  </summary>
                  <pre>{JSON.stringify(fork.server, null, 2)}</pre>
                </details>
                {fork.allowance < fork.required && (
                  <button
                    onClick={() =>
                      void request(async () =>
                        setFork(await approveFork(draft, fork)),
                      )
                    }
                  >
                    {"Approve spending limit"}
                  </button>
                )}
              </>
            )}
            <button
              className="primary"
              disabled={
                !!fork &&
                (fork.allowance < fork.required || fork.balance < fork.required)
              }
              onClick={() => void request(submit)}
            >
              {"Sign & place order"}
            </button>
          </div>
        )}
      </fieldset>
      {status && <p role="status">{status}</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </section>
  );
}
