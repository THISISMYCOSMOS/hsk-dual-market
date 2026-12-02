import { useEffect, useId, useRef, useState } from "react";
import { stringToHex } from "viem";
import { api } from "./engine";
import { chatStream, conversation, conversations, deleteConversation } from "./copilot";
import type { ChatValues, Conversation, Field, MonitorRequest, Reply, StructuredResult, Value } from "./copilot";
import { AnswerText, Facts, Results, Sources, dateTimeFormat } from "./CopilotContent";
import "./order-assistant.css";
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
const poolRefreshMs = 15_000;
const toolProgress: Record<string, string> = {
  get_pool_state: "Fetching live market data…",
  get_pool_activity: "Reading recent swaps…",
  get_price_impact: "Simulating the trade…",
  get_pool_twap: "Reading the time-weighted price…",
  get_market_price_gap: "Checking other price sources…",
  compare_execution_routes: "Comparing execution routes…",
  analyze_pool_risk: "Analyzing pool liquidity and risk…",
  read_order: "Checking order status…",
  read_wallet: "Checking wallet balance…",
  prepare_order: "Preparing draft order fields…",
  get_private_order_status: "Checking order status…",
  get_private_wallet: "Checking wallet balance…",
  project_private_funding: "Calculating the funding shortfall…",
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

function PoolMonitor() {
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
  return <details className="assistant-pool">
    <summary>HashKey Chain pool</summary>
    <div className="assistant-live assistant-pool-body">
      <p className="assistant-state" role="status">
        {pool?.state === "AVAILABLE" ? "WHSK / USDT" : pool || failed ? "Pool data unavailable" : "Checking pool…"}
      </p>
      {pool && <>
        <p dir="auto">{pool.explanation}</p>
        <Facts facts={Object.fromEntries(Object.entries(pool.facts).filter(([label]) => label !== "Pair" && label !== "Pool"))} />
        {pool.facts.Pool && <p className="assistant-pool-address">
          Pool address <code>{pool.facts.Pool}</code>
        </p>}
        <p className="assistant-pool-source">
          {pool.source}{pool.block ? " · Block " + pool.block : ""}
          {observed && <> · Observed <time dateTime={observed.toISOString()}>{dateTimeFormat.format(observed)}</time></>}
          {checked && <> · Checked <time dateTime={checked.toISOString()}>{dateTimeFormat.format(checked)}</time></>}
        </p>
      </>}
    </div>
  </details>;
}

export function OrderChat({
  context, current, orderId, orderToken, walletAddress, goalTarget, goalDeadline,
  pair, apply, applyFields, sessionToken, monitor, notice, disabled, title = "Order assistant",
}: {
  context: MonitorRequest["context"];
  current: ChatValues;
  orderId?: string;
  orderToken?: string;
  walletAddress?: string;
  goalTarget?: string;
  goalDeadline?: number;
  pair?: string;
  apply?: (values: ChatValues) => void;
  applyFields?: readonly Field[];
  sessionToken?: string;
  monitor?: (data: MonitorRequest, signal: AbortSignal) => Promise<MonitorView>;
  notice?: { status: string; detail?: string };
  disabled?: boolean;
  title?: string;
}) {
  const messageId = useId();
  const active = useRef<AbortController | null>(null);
  const historyAction = useRef<AbortController | null>(null);
  const chatOptions = useRef<HTMLDetailsElement | null>(null);
  const dialog = useRef<HTMLDialogElement | null>(null);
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
  const [partial, setPartial] = useState("");
  const [progress, setProgress] = useState("");
  const [pendingResults, setPendingResults] = useState<StructuredResult[]>([]);
  const [conversationId, setConversationId] = useState<string>();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [verifyingWallet, setVerifyingWallet] = useState(false);
  const [savedChats, setSavedChats] = useState<Conversation[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const busy = !!pendingMessage;
  const currentSnapshot = JSON.stringify({ current, orderId, orderToken, walletAddress, goalTarget, goalDeadline, pair });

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

  useEffect(() => () => {
    active.current?.abort();
    historyAction.current?.abort();
  }, []);

  useEffect(() => {
    if (expanded && dialog.current && !dialog.current.open) dialog.current.showModal();
  }, [expanded]);

  useEffect(() => {
    if (thread.current) thread.current.scrollTop = thread.current.scrollHeight;
  }, [history, pendingMessage, partial, pendingResults, expanded, collapsed]);

  const fields = Object.keys(labels) as Field[];
  const proposed = reply ? fields.filter((field) => field in reply.proposals && (!applyFields || applyFields.includes(field))) : [];
  const conflicts = proposed.filter((field) => reply?.comparison[field]?.relation === "conflict");
  const selected = proposed.filter((field) =>
    choices[field] === "proposed" || reply?.comparison[field]?.relation === "new");
  const linked = conflicts.includes("side") && proposed.includes("price");
  const inconsistent = linked && selected.includes("side") !== selected.includes("price");
  const stale = !!reply && snapshot !== currentSnapshot;

  async function send(message = text, forceRefresh = false) {
    const question = message.trim();
    if (active.current || historyAction.current || !question) return;
    const controller = new AbortController();
    active.current = controller;
    setPendingMessage(question);
    setPartial("");
    setProgress("Checking…");
    setPendingResults([]);
    setText("");
    setReply(null);
    setError("");
    setFeedback("");
    try {
      const data = {
        context, text: question, current, orderId, orderToken, walletAddress, goalTarget, goalDeadline,
        conversationId, forceRefresh: forceRefresh || undefined, pair: pair ?? (context === "retail" ? "WHSK/USDT" : undefined),
      };
      const runningTools = new Set<string>();
      const result = await chatStream(data, controller.signal, (event) => {
        if (controller.signal.aborted) return;
        if (event.type === "tool_started" || event.type === "tool_completed") {
          if (event.type === "tool_started") runningTools.add(event.tool);
          else runningTools.delete(event.tool);
          const tool = runningTools.values().next().value;
          setProgress(tool ? toolProgress[tool] ?? "Reading trade data…" : "Preparing the reply…");
        }
        if (event.type === "text_delta") setPartial((currentText) => currentText + event.text);
        if (event.type === "structured_result") setPendingResults(event.result);
      }, sessionToken);
      if (controller.signal.aborted) return;
      if (result.conversationId) setConversationId(result.conversationId);
      setReply(result);
      setHistory((previous) => [...previous.slice(-19), { question, answer: result }]);
      setSnapshot(currentSnapshot);
      setChoices({});
    } catch {
      if (controller.signal.aborted) return;
      setText(question);
      setError("The order assistant could not complete this reply. Try sending it again.");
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
    setPartial("");
    setPendingResults([]);
  }

  function newChat() {
    stop();
    setText("");
    setReply(null);
    setConversationId(undefined);
    setHistory([]);
    setChoices({});
    setError("");
    setFeedback("");
    setHistoryOpen(false);
    composer.current?.focus();
  }

  async function withHistory(action: (signal: AbortSignal) => Promise<void>) {
    if (historyAction.current || active.current) return;
    const controller = new AbortController();
    historyAction.current = controller;
    setLoadingHistory(true);
    setError("");
    try {
      await action(controller.signal);
    } catch {
      if (!controller.signal.aborted) setError("Chat history could not be loaded or changed.");
    } finally {
      if (historyAction.current === controller) {
        historyAction.current = null;
        setLoadingHistory(false);
      }
    }
  }

  function showHistory() {
    if (chatOptions.current) chatOptions.current.open = false;
    setHistoryOpen((open) => !open);
    if (!historyOpen) void withHistory(async (signal) => {
      const items = await conversations(context, signal, sessionToken);
      if (!signal.aborted) setSavedChats(items.filter((item) => item.context === context));
    });
  }

  function openChat(id: string) {
    void withHistory(async (signal) => {
      const saved = await conversation(id, context, signal, sessionToken);
      if (signal.aborted) return;
      newChat();
      setConversationId(saved.id);
      setHistory(saved.messages.slice(-20).map(({ text, reply }) => ({ question: text, answer: reply })));
    });
  }

  function removeChat(id: string) {
    void withHistory(async (signal) => {
      await deleteConversation(id, context, signal, sessionToken);
      if (signal.aborted) return;
      setSavedChats((items) => items.filter((item) => item.id !== id));
      if (conversationId === id) {
        newChat();
        setHistoryOpen(true);
      }
    });
  }

  async function verifyWallet() {
    if (verifyingWallet) return;
    const provider = window.ethereum;
    if (!provider || !walletAddress) {
      setError("Connect the wallet that placed this order and try again.");
      return;
    }
    setVerifyingWallet(true);
    setError("");
    try {
      const [account] = await provider.request({ method: "eth_accounts" });
      if (account?.toLowerCase() !== walletAddress.toLowerCase()) {
        throw Error("Select the wallet that placed this order.");
      }
      const body = { walletAddress: account };
      const challenge = await api<{ message: string }>("/agent/wallet/challenge", body);
      const signature = await provider.request({ method: "personal_sign", params: [stringToHex(challenge.message), account] });
      await api<unknown>("/agent/wallet/verify", { ...body, signature });
      setFeedback("Wallet verified. Send your order question again to read its status.");
    } catch {
      setError("Wallet verification did not complete. Check the selected account and try again.");
    } finally {
      setVerifyingWallet(false);
    }
  }

  function toggleExpanded() {
    if (chatOptions.current) chatOptions.current.open = false;
    setCollapsed(false);
    setExpanded((value) => !value);
  }

  function toggleCollapsed() {
    if (chatOptions.current) chatOptions.current.open = false;
    setExpanded(false);
    setCollapsed((value) => !value);
  }

  function confirm() {
    if (!reply || !apply || stale || inconsistent || disabled
      || !selected.length || conflicts.some((field) => !choices[field])) return;
    apply(Object.fromEntries(selected.map((field) => [field, reply.proposals[field]])));
    setReply(null);
    setFeedback("Changes applied to the order form. Review the order before signing.");
  }

  const orderStatus = notice?.status || live?.state;

  const panel = <aside className="order-assistant" aria-label={title}>
    <header className="assistant-header">
      <h2>{title}</h2>
      <div className="assistant-header-actions">
        {!collapsed && <button type="button" className="assistant-quiet" disabled={loadingHistory} onClick={newChat}>New chat</button>}
        {collapsed ? <button type="button" className="assistant-quiet" onClick={toggleCollapsed}>Open chat</button>
          : <details className="assistant-options" ref={chatOptions}>
            <summary aria-label="Chat options">⋯</summary>
            <div>
              <button type="button" className="assistant-quiet" disabled={busy || loadingHistory} onClick={showHistory}>Chat history</button>
              <button type="button" className="assistant-quiet" onClick={toggleExpanded}>{expanded ? "Restore panel" : "Expand chat"}</button>
              <button type="button" className="assistant-quiet" onClick={toggleCollapsed}>Collapse chat</button>
              {history.length > 0 && <button type="button" className="assistant-quiet" disabled={busy || loadingHistory}
                onClick={() => {
                  if (chatOptions.current) chatOptions.current.open = false;
                  void send(history[history.length - 1].question);
                }}>Regenerate last reply</button>}
            </div>
          </details>}
      </div>
    </header>
    <div className="assistant-content" hidden={collapsed}>
      {historyOpen && <section className="assistant-history" aria-label="Chat history">
        {loadingHistory && <p role="status">Loading history…</p>}
        {!loadingHistory && savedChats.length === 0 && <p>No previous chats.</p>}
        {savedChats.length > 0 && <ul>{savedChats.map((item) => <li key={item.id}>
          <button type="button" className="assistant-quiet" disabled={loadingHistory} onClick={() => openChat(item.id)}>{item.title}</button>
          <button type="button" className="assistant-quiet" disabled={loadingHistory} aria-label={"Delete " + item.title} onClick={() => removeChat(item.id)}>Delete</button>
        </li>)}</ul>}
        <button type="button" className="assistant-quiet" onClick={() => setHistoryOpen(false)}>Close history</button>
      </section>}
      {(orderStatus || notice?.detail || refreshing) && <section className="assistant-live" aria-label="Live order status">
        {orderStatus && <p className="assistant-state" role="status">{orderStatus}</p>}
        {notice?.detail ? <p>{notice.detail}</p> : live && <p lang="ko">{live.explanation}</p>}
        {refreshing && <p>Refreshing order status…</p>}
        <Facts facts={live ? Object.fromEntries(Object.entries(live.facts).filter(([label]) => label !== "Order status")) : undefined} />
        {updates.length > 1 && <details>
          <summary>Recent order updates</summary>
          <ol>{updates.slice(0, -1).map((update, index) => <li key={index}>{update.state} · <span lang="ko">{update.explanation}</span></li>)}</ol>
        </details>}
      </section>}
      {context === "retail" && <PoolMonitor />}
      <div className="assistant-thread" ref={thread} aria-label="Conversation" aria-live="polite">
        {history.map(({ question, answer }, index) => (
          <div className="assistant-exchange" key={index}>
            <p className="assistant-question" dir="auto">{question}</p>
            <div className="assistant-answer">
              {(answer.explanation || answer.question) && <AnswerText text={answer.explanation || answer.question || ""} />}
              {answer.unsupported && <p>Not applied · {answer.unsupported}</p>}
              <Facts facts={{ ...answer.facts, ...Object.fromEntries(
                Object.entries(answer.proposals).map(([field, value]) => [labels[field as Field], textValue(value)]),
              ) }} />
              <Results results={answer.results} existingFacts={answer.facts} />
              {context === "retail" && answer.needsWalletProof && !busy && index === history.length - 1 &&
                <button type="button" className="assistant-quiet" disabled={verifyingWallet} onClick={() => void verifyWallet()}>
                  Verify wallet
                </button>}
              <Sources sources={answer.sources} onRefresh={!busy && index === history.length - 1 && answer.sources?.some((source) => source.chainId === 177)
                ? () => void send(question, true) : undefined} />
            </div>
          </div>
        ))}
        {busy && <div className="assistant-exchange">
          <p className="assistant-question" dir="auto">{pendingMessage}</p>
          {!partial && <p className="assistant-progress" role="status">{progress}</p>}
          {partial && <div className="assistant-answer"><AnswerText text={partial} /></div>}
          <Results results={pendingResults} />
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
      <div className="assistant-compose">
        <textarea ref={composer} value={text} disabled={busy || loadingHistory} maxLength={1000} rows={1}
          aria-label={context === "retail" ? "Ask about your order or the pool" : "Ask about your order"}
          placeholder="Type a message"
          onChange={(event) => { setText(event.target.value); setError(""); }}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && !busy && text.trim()) {
              event.preventDefault();
              void send();
            }
          }} />
        {busy ? <button type="button" onClick={() => { stop(); setText(pendingMessage); }}>Stop response</button>
          : <button type="button" disabled={!text.trim() || loadingHistory} onClick={() => void send()}>Send</button>}
      </div>
    </div>
  </aside>;

  return expanded ? <dialog className="assistant-expanded" ref={dialog} aria-label={title}
    onCancel={(event) => { event.preventDefault(); setExpanded(false); }}>
    {panel}
  </dialog> : panel;
}
