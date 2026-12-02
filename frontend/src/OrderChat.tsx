import { useEffect, useId, useRef, useState } from "react";
import { api } from "./engine";
import "./order-assistant.css";

type Value = string | boolean;
type Field = "amount" | "price" | "hours" | "side" | "allowPartial" | "allowDex"
  | "fee" | "serviceFee" | "saving" | "allowAutoExecution";
export type ChatValues = Partial<Record<Field, Value>>;
export type MonitorRequest = {
  context: "retail" | "institution";
  orderId?: string;
  orderToken?: string;
};
type Continuation = {
  topic: "order" | "wallet" | "goal" | "draft" | "pool";
  target?: string | null;
  field?: "amount" | "price" | "hours" | null;
};
type ChatRequest = MonitorRequest & {
  continuation?: Continuation | null;
  current: ChatValues;
  text: string;
  walletAddress?: string;
  goalTarget?: string;
  goalDeadline?: number;
};
export type MonitorView = {
  state: string;
  revision: string;
  terminal: boolean;
  explanation: string;
  facts: Record<string, string>;
};
type PoolView = {
  state: "AVAILABLE" | "UNAVAILABLE";
  source: string;
  block: string | null;
  checkedAt: number;
  observedAt?: number | null;
  explanation: string;
  facts: Record<string, string>;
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
  continuation?: Continuation | null;
};
const prompts = [
  { label: "Order status", text: "Why is my order waiting?" },
  { label: "Wallet balance", text: "What is my wallet balance?" },
  { label: "Funding goal", text: "How much more do I need to reach my funding target?" },
];
const poolPrompt = { label: "Pool status", text: "HashKey Chain WHSK/USDT 풀 상태를 설명해 줘." };
const poolRefreshMs = 15_000;
const poolTimeFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

const labels: Record<Field, string> = {
  amount: "Quantity", price: "Limit price", hours: "Expiry hours", side: "Side",
  allowPartial: "Partial fills", allowDex: "DEX remainder", fee: "Maximum cost",
  serviceFee: "Maximum service fee", saving: "Minimum savings", allowAutoExecution: "Automatic execution",
};
const effects = { unchanged: "Unchanged", change: "", strengthen: "Stricter limit", weaken: "Looser limit" };
function textValue(value?: Value) {
  return value === undefined || value === "" ? "—" : typeof value === "boolean" ? (value ? "Enabled" : "Disabled") : value;
}

function Facts({ facts }: { facts?: Record<string, string> }) {
  return facts && Object.keys(facts).length > 0 ? <dl className="assistant-facts">
    {Object.entries(facts).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
  </dl> : null;
}

function PoolMonitor() {
  const headingId = useId();
  const [pool, setPool] = useState<PoolView>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let refreshing = false;

    async function refresh() {
      if (document.hidden || refreshing || controller.signal.aborted) return;
      clearTimeout(timer);
      refreshing = true;
      try {
        const result = await api<PoolView>("/agent/pool-monitor", undefined, controller.signal);
        if (controller.signal.aborted) return;
        setPool(result);
        setFailed(false);
      } catch {
        if (controller.signal.aborted) return;
        setPool(undefined);
        setFailed(true);
      } finally {
        refreshing = false;
        if (!controller.signal.aborted && !document.hidden) timer = setTimeout(refresh, poolRefreshMs);
      }
    }

    function onVisibilityChange() {
      if (document.hidden) clearTimeout(timer);
      else void refresh();
    }

    void refresh();
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, []);

  const observed = pool?.observedAt ? new Date(pool.observedAt * 1000) : null;
  const checked = pool ? new Date(pool.checkedAt * 1000) : null;
  return <section className="assistant-live assistant-pool" aria-labelledby={headingId}>
    <h3 id={headingId}>HashKey Chain pool</h3>
    <p className="assistant-state" role="status">
      {pool?.state === "AVAILABLE" ? "WHSK / USDT" : pool || failed ? "Pool data unavailable" : "Checking pool…"}
    </p>
    {pool && <>
      <p dir="auto">{pool.explanation}</p>
      <Facts facts={pool.facts} />
      <p className="assistant-pool-source">
        {pool.source}{pool.block ? " · Block " + pool.block : ""}
        {observed && <> · Observed <time dateTime={observed.toISOString()}>{poolTimeFormat.format(observed)}</time></>}
        {checked && <> · Checked <time dateTime={checked.toISOString()}>{poolTimeFormat.format(checked)}</time></>}
      </p>
    </>}
  </section>;
}

export function OrderChat({ context, current, orderId, orderToken, walletAddress, goalTarget, goalDeadline, apply, request, monitor, notice, disabled, title = "Order assistant" }: {
  context: ChatRequest["context"];
  current: ChatValues;
  orderId?: string;
  orderToken?: string;
  walletAddress?: string;
  goalTarget?: string;
  goalDeadline?: number;
  apply?: (values: ChatValues) => void;
  request?: (data: ChatRequest, signal: AbortSignal) => Promise<Reply>;
  monitor?: (data: MonitorRequest, signal: AbortSignal) => Promise<MonitorView>;
  notice?: { status: string; detail?: string };
  disabled?: boolean;
  title?: string;
}) {
  const messageId = useId();
  const active = useRef<AbortController | null>(null);
  const composer = useRef<HTMLTextAreaElement | null>(null);
  const thread = useRef<HTMLDivElement | null>(null);
  const monitorRef = useRef(monitor);
  monitorRef.current = monitor;
  const [text, setText] = useState("");
  const [reply, setReply] = useState<Reply | null>(null);
  const [history, setHistory] = useState<{ question: string; answer: Reply }[]>([]);
  const [updates, setUpdates] = useState<MonitorView[]>([]);
  const [live, setLive] = useState<MonitorView | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [snapshot, setSnapshot] = useState("");
  const [choices, setChoices] = useState<Partial<Record<Field, "current" | "proposed">>>({});
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState("");
  const [pendingMessage, setPendingMessage] = useState("");
  const busy = !!pendingMessage;
  const currentSnapshot = JSON.stringify({ current, orderId, orderToken, walletAddress, goalTarget, goalDeadline });

  useEffect(() => {
    setLive(null);
    setUpdates([]);
    setRefreshing(false);
    if (!orderId && !orderToken) return;
    let lastRevision = "";
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    async function refresh() {
      if (controller.signal.aborted) return;
      let terminal = false;
      try {
        if (!document.hidden) {
          const data = { context, orderId, orderToken };
          const result = monitorRef.current
            ? await monitorRef.current(data, controller.signal)
            : await api<MonitorView>("/agent/order-monitor", data, controller.signal);
          if (controller.signal.aborted) return;
          setLive(result);
          setRefreshing(false);
          if (lastRevision !== result.revision) {
            lastRevision = result.revision;
            setUpdates((previous) => [...previous.slice(-3), result]);
          }
          terminal = result.terminal;
        }
      } catch {
        if (!controller.signal.aborted) setRefreshing(true);
      }
      if (!terminal && !controller.signal.aborted) timer = setTimeout(refresh, 3000);
    }
    void refresh();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [context, orderId, orderToken]);

  useEffect(() => () => active.current?.abort(), []);

  useEffect(() => {
    if (thread.current) thread.current.scrollTop = thread.current.scrollHeight;
  }, [history, pendingMessage]);

  const fields = Object.keys(labels) as Field[];
  const proposed = reply ? fields.filter((field) => field in reply.proposals) : [];
  const conflicts = proposed.filter((field) => reply?.comparison[field]?.relation === "conflict");
  const selected = proposed.filter((field) =>
    choices[field] === "proposed" || reply?.comparison[field]?.relation === "new");
  const linked = conflicts.includes("side") && proposed.includes("price");
  const inconsistent = linked && selected.includes("side") !== selected.includes("price");
  const stale = !!reply && snapshot !== currentSnapshot;

  async function send(message = text) {
    const question = message.trim();
    if (active.current || !question) return;
    const controller = new AbortController();
    active.current = controller;
    setPendingMessage(question);
    setText("");
    setReply(null);
    setError("");
    setFeedback("");
    try {
      const continuation = history[history.length - 1]?.answer.continuation;
      const data = { context, text: question, current, orderId, orderToken, walletAddress, goalTarget, goalDeadline, continuation };
      const result = await (request ? request(data, controller.signal) : api<Reply>("/agent/order-chat", data, controller.signal));
      if (controller.signal.aborted) return;
      setReply(result);
      setHistory((previous) => [...previous.slice(-19), { question: data.text, answer: result }]);
      setSnapshot(currentSnapshot);
      setChoices({});
    } catch {
      if (controller.signal.aborted) return;
      setText(question);
      setError("The order assistant could not read this request. Try sending it again.");
    } finally {
      if (active.current === controller) {
        active.current = null;
        setPendingMessage("");
      }
    }
  }

  function stop() {
    active.current?.abort();
    active.current = null;
    setPendingMessage("");
  }

  function newChat() {
    stop();
    setText("");
    setReply(null);
    setHistory([]);
    setChoices({});
    setError("");
    setFeedback("");
    composer.current?.focus();
  }

  function confirm() {
    if (!reply || !apply || stale || inconsistent || disabled
      || !selected.length || conflicts.some((field) => !choices[field])) return;
    apply(Object.fromEntries(selected.map((field) => [field, reply.proposals[field]])));
    setReply(null);
    setFeedback("Changes applied to the order form. Review the order before signing.");
  }

  return <aside className="order-assistant" aria-label={title}>
    <header className="assistant-header">
      <h2>{title}</h2>
      <button type="button" className="assistant-quiet" onClick={newChat}>New chat</button>
    </header>
    <section className="assistant-live" aria-label="Live order status">
      <p className="assistant-state" role="status">{notice?.status || live?.state || "Waiting for an order"}</p>
      {notice?.detail ? <p>{notice.detail}</p> : live && <p lang="ko">{live.explanation}</p>}
      {refreshing && <p>Refreshing order status…</p>}
      <Facts facts={live ? Object.fromEntries(Object.entries(live.facts).filter(([label]) => label !== "Order status")) : undefined} />
      {updates.length > 1 && <details>
        <summary>Recent order updates</summary>
        <ol>{updates.slice(0, -1).map((update, index) => <li key={index}>{update.state} · <span lang="ko">{update.explanation}</span></li>)}</ol>
      </details>}
    </section>
    {context === "retail" && <PoolMonitor />}
    <div className="assistant-thread" ref={thread} aria-label="Conversation" aria-live="polite">
      {history.map(({ question, answer }, index) => (
        <div className="assistant-exchange" key={index}>
          <p className="assistant-question" dir="auto">{question}</p>
          <div className="assistant-answer">
            {(answer.explanation || answer.question) && <p dir="auto">{answer.explanation || answer.question}</p>}
            {answer.unsupported && <p>Not applied · {answer.unsupported}</p>}
            <Facts facts={{ ...answer.facts, ...Object.fromEntries(
              Object.entries(answer.proposals).map(([field, value]) => [labels[field as Field], textValue(value)]),
            ) }} />
          </div>
        </div>
      ))}
      {busy && <div className="assistant-exchange">
        <p className="assistant-question" dir="auto">{pendingMessage}</p>
        <p className="assistant-progress" role="status">Checking…</p>
      </div>}
      {error && <p role="alert">{error}</p>}
      {feedback && <p role="status">{feedback}</p>}
      <div className="assistant-draft">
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
        {reply && !apply && proposed.length > 0 && <p>Review the proposed terms in the limit order form.</p>}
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
        {stale && proposed.length > 0 && <p>Order fields changed. Send the message again before applying.</p>}
      </div>
    </div>
    {history.length === 0 && !busy && <div className="assistant-prompts" aria-label="Suggested questions">
      {(context === "retail" ? [...prompts, poolPrompt] : prompts).map((prompt) => <button type="button" className="assistant-quiet" key={prompt.label}
        onClick={() => void send(prompt.text)}>{prompt.label}</button>)}
    </div>}
    <div className="assistant-compose">
      <label htmlFor={messageId}>{context === "retail" ? "Ask about your order or the pool" : "Ask about your order"}</label>
      <textarea id={messageId} ref={composer} value={text} disabled={busy} maxLength={1000} rows={2}
        placeholder="Why is my order waiting?"
        onChange={(event) => { setText(event.target.value); setError(""); }}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && !busy && text.trim()) {
            event.preventDefault();
            void send();
          }
        }} />
      <div className="assistant-compose-actions">
        {busy ? <button type="button" onClick={() => { stop(); setText(pendingMessage); }}>Stop response</button>
          : <button type="button" disabled={!text.trim()} onClick={() => void send()}>Send</button>}
      </div>
    </div>
  </aside>;
}
