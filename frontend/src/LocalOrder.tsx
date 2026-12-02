import { OrderChat } from "./OrderChat";
import { createPortal } from "react-dom";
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
  assistantHost,
  trackedOrderId,
}: {
  account: Address | null;
  chain: number | null;
  demoSigner?: PrivateKeyAccount;
  onRegistered?: (id: string) => void;
  assistantHost?: HTMLElement | null;
  trackedOrderId?: string;
  preorder?: Pick<Terms, "side" | "amount">;
}) {
  const [terms, setTerms] = useState<Terms>(() => ({
      ...initial,
      ...preorder,
    })),
    [text, setText] = useState(""),
    [intent, setIntent] = useState<Intent | null>(null);
  const [reviewed, setDraft] = useState<Order | null>(null),
    [status, setStatus] = useState(""),
    [error, setError] = useState("");
  const [lastOrder, setLastOrder] = useState<{ id: string; account: Address }>();
  const [fork, setFork] = useState<ForkReview | null>(null),
    [mode, setMode] = useState("UNVERIFIED");
  const draft = chain === 31337 && reviewed?.maker === account ? reviewed : null;
  // The chat reads balances only for a wallet this browser has proven. The MOCK demo account has no
  // wallet extension to sign with, so it proves itself once with its own in-page key.
  useEffect(() => {
    if (!demoSigner) return;
    const body = { walletAddress: demoSigner.address };
    api<{ message: string }>("/agent/wallet/challenge", body)
      .then(({ message }) => demoSigner.signMessage({ message }))
      .then((signature) => api<unknown>("/agent/wallet/verify", { ...body, signature }))
      .catch(() => {});
  }, [demoSigner]);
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
    setTerms((prev) => ({
      ...prev,
      price: key === "side" && prev.side !== value ? "" : prev.price,
      [key]: value,
    }));
    setDraft(null);
    setFork(null);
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
  useEffect(() => {
    setDraft(null);
    setFork(null);
    setStatus("");
  }, [account, chain]);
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
      throw Error("The local account is unavailable on this network.");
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
    setLastOrder({ id: result.orderId, account });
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
  const assistant = (
      <OrderChat context="retail" walletAddress={demoSigner ? undefined : account ?? undefined} orderId={lastOrder?.account === account ? lastOrder?.id : trackedOrderId}
        current={{ side: terms.side, amount: terms.amount, price: terms.price, hours: terms.hours,
          allowPartial: terms.allowPartial, allowDex: terms.allowDex, fee: terms.fee,
          serviceFee: terms.serviceFee, saving: terms.saving, allowAutoExecution: terms.allowAutoExecution }}
        notice={error ? { status: "Order needs attention", detail: error } : undefined}
        disabled={working} apply={(changes) => {
        setTerms((previous) => ({...previous, ...changes} as Terms));
        setDraft(null); setFork(null); setStatus(""); setError("");
      }} />
  );
  return (
    <section className="panel">
      {assistantHost === undefined ? assistant : assistantHost ? createPortal(assistant, assistantHost) : null}
      {!preorder && (
        <>
          <div className="section-head">
            <h2>Signed order</h2>
            <Tag>
              {mode === "FORK"
                ? "HSK fork"
                : mode === "MOCK"
                  ? "Local order book"
                  : mode}{" "}
              · 31337
            </Tag>
          </div>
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
                      price: intent.price || (side === terms.side ? terms.price : ""),
                      hours: intent.hours || terms.hours,
                      allowPartial: intent.allowPartial ?? terms.allowPartial,
                    });
                    setDraft(null);
                    setFork(null);
                    setIntent(null);
                    setStatus("");
                    setError("");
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
            Side
            <select
              aria-label="Side"
              value={terms.side}
              onChange={(e) => update("side", e.target.value as Terms["side"])}
            >
              <option value="SELL">Sell</option>
              <option value="BUY">Buy</option>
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
            terms.side === "SELL"
              ? "Minimum sale price · USDT/WHSK"
              : "Maximum purchase price · USDT/WHSK",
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
      {status && <p role="status" aria-label="Order registration">{status}</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </section>
  );
}
