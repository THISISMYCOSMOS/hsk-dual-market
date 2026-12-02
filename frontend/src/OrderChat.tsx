import { useId, useRef, useState } from "react";
import { api } from "./engine";

type Value = string | boolean;
type Field = "amount" | "price" | "hours" | "side" | "allowPartial" | "allowDex"
  | "fee" | "serviceFee" | "saving" | "allowAutoExecution";
export type ChatValues = Partial<Record<Field, Value>>;
type ChatRequest = {
  context: "retail" | "institution";
  current: ChatValues;
  text: string;
  orderId?: string;
  orderToken?: string;
  walletAddress?: string;
  goalTarget?: string;
  goalDeadline?: number;
};
type Reply = {
  proposals: ChatValues;
  comparison: Partial<Record<Field, {
    relation: "same" | "new" | "conflict";
    effect: "unchanged" | "change" | "strengthen" | "weaken";
  }>>;
  question: string | null;
  unsupported: string | null;
  explanation: string | null;
  facts?: Record<string, string>;
};
const labels: Record<Field, string> = {
  amount: "Quantity", price: "Limit price", hours: "Expiry hours", side: "Side",
  allowPartial: "Partial fills", allowDex: "DEX remainder", fee: "Maximum cost",
  serviceFee: "Maximum service fee", saving: "Minimum savings", allowAutoExecution: "Automatic execution",
};
const effects = { unchanged: "Unchanged", change: "", strengthen: "Stricter limit", weaken: "Looser limit" };
function textValue(value?: Value) {
  return value === undefined || value === "" ? "—" : typeof value === "boolean" ? (value ? "Enabled" : "Disabled") : value;
}

export function OrderChat({ context, current, orderId, orderToken, walletAddress, goalTarget, goalDeadline, apply, request, disabled }: {
  context: ChatRequest["context"];
  current: ChatValues;
  orderId?: string;
  orderToken?: string;
  walletAddress?: string;
  goalTarget?: string;
  goalDeadline?: number;
  apply?: (values: ChatValues) => void;
  request?: (data: ChatRequest) => Promise<Reply>;
  disabled?: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const messageId = useId();
  const lock = useRef(false);
  const [text, setText] = useState("");
  const [reply, setReply] = useState<Reply | null>(null);
  const [snapshot, setSnapshot] = useState("");
  const [choices, setChoices] = useState<Partial<Record<Field, "current" | "proposed">>>({});
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const currentSnapshot = JSON.stringify({ current, orderId, orderToken, walletAddress, goalTarget, goalDeadline });
  const fields = Object.keys(labels) as Field[];
  const proposed = reply ? fields.filter((field) => field in reply.proposals) : [];
  const conflicts = proposed.filter((field) => reply?.comparison[field]?.relation === "conflict");
  const selected = proposed.filter((field) =>
    choices[field] === "proposed" || reply?.comparison[field]?.relation === "new");
  const linked = conflicts.includes("side") && proposed.includes("price");
  const inconsistent = linked && selected.includes("side") !== selected.includes("price");
  const stale = !!reply && snapshot !== currentSnapshot;

  async function send() {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setReply(null);
    setError("");
    setFeedback("");
    try {
      const data = { context, text: text.trim(), current, orderId, orderToken, walletAddress, goalTarget, goalDeadline };
      setReply(await (request ? request(data) : api<Reply>("/agent/order-chat", data)));
      setSnapshot(currentSnapshot);
      setChoices({});
    } catch {
      setError("The order chat could not read this request.");
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  function confirm() {
    if (!reply || !apply || stale || inconsistent || disabled
      || !selected.length || conflicts.some((field) => !choices[field])) return;
    apply(Object.fromEntries(selected.map((field) => [field, reply.proposals[field]])));
    setReply(null);
    setText("");
    setFeedback("Changes applied to the order form. Review the order before signing.");
  }

  return <>
    <button type="button" disabled={disabled} onClick={() => dialog.current?.showModal()}>Open order chat</button>
    <dialog ref={dialog} aria-label="Order chat" style={{ maxWidth: "min(90vw, 42rem)", maxHeight: "85vh", overflow: "auto" }}>
      <h2>Order chat</h2>
      <label htmlFor={messageId}>Message</label>
      <textarea id={messageId} value={text} disabled={busy} maxLength={1000} onChange={(event) => {
        setText(event.target.value);
        setReply(null);
        setFeedback("");
        setError("");
      }} />
      <button type="button" disabled={busy || !text.trim()} onClick={() => void send()}>
        {busy ? "Checking…" : "Send"}
      </button>
      {error && <p role="alert">{error}</p>}
      {feedback && <p role="status">{feedback}</p>}
      {reply?.explanation && <p role="status">{reply.explanation}</p>}
      {!!Object.keys(reply?.facts ?? {}).length && <dl>{Object.entries(reply?.facts ?? {}).map(([label, value]) =>
        <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>}
      {reply?.question && <p role="status">{reply.question}</p>}
      {reply?.unsupported && <p role="status">Not applied · {reply.unsupported}</p>}
      {reply && apply && proposed.map((field) => {
        const detail = reply.comparison[field];
        return <fieldset key={field}>
          <legend>{labels[field]}</legend>
          <p>{textValue(current[field])} → {textValue(reply.proposals[field])}</p>
          {detail?.effect && effects[detail.effect] && <p>{effects[detail.effect]}</p>}
          {detail?.relation === "conflict" && (["current", "proposed"] as const).map((choice) =>
            <label key={choice}>
              <input type="radio" name={messageId + "-" + field} checked={choices[field] === choice}
                onChange={() => setChoices((previous) => ({ ...previous, [field]: choice }))} />
              {choice === "current" ? "Keep current" : "Use proposal"}
            </label>
          )}
        </fieldset>;
      })}
      {reply && apply && proposed.length > 0 && <>
        {inconsistent && <p>Choose side and limit price together.</p>}
        <details>
          <summary>Final order form conditions</summary>
          <dl>{fields.filter((field) => field in current || field in reply.proposals).map((field) =>
            <div key={field}>
              <dt>{labels[field]}</dt><dd>{textValue(selected.includes(field) ? reply.proposals[field] : current[field])}</dd>
            </div>
          )}</dl>
        </details>
        <button type="button"
          disabled={disabled || stale || inconsistent || conflicts.some((field) => !choices[field]) || !selected.length}
          onClick={confirm}>Confirm selected changes</button>
      </>}
      {stale && <p>Order fields changed. Send the message again before applying.</p>}
      <button type="button" onClick={() => dialog.current?.close()}>Close</button>
    </dialog>
  </>;
}
