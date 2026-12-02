import { useState } from "react";
import { api } from "./engine";

type Value = string | boolean | undefined;
type Values = Record<string, Value>;
type Reply = { proposals: Record<string, string | boolean>; comparison?: Record<string, {relation: string; effect: string}>; question: string | null; unsupported: string | null; llmCalls: number; tokens: number };
const labels: Record<string, string> = { amount: "Quantity", price: "Limit price", hours: "Expiry hours", side: "Side", allowPartial: "Partial fills", allowDex: "DEX remainder", fee: "Maximum cost", serviceFee: "Maximum service fee", saving: "Minimum savings", allowAutoExecution: "Automatic execution" };
export function OrderChat({ context, current, apply }: { context: "retail" | "institution"; current: Values; apply: (values: Record<string, string | boolean>) => void }) {
  const [open, setOpen] = useState(false), [text, setText] = useState(""), [reply, setReply] = useState<Reply | null>(null), [snapshot, setSnapshot] = useState(""), [selected, setSelected] = useState<Record<string, boolean>>({}), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const currentSnapshot = JSON.stringify(current);
  async function send() {
    setBusy(true); setError(""); setReply(null);
    try {
      const result = await api<Reply>("/agent/order-chat", { context, text, current });
      setSnapshot(currentSnapshot); setReply(result); setSelected({});
    } catch { setError("The chat service is unavailable."); }
    finally { setBusy(false); }
  }
  return <>
    <button type="button" onClick={() => setOpen(true)}>Open order chat</button>
    {open && <div role="dialog" aria-modal="true" aria-label="Order chat" style={{position:"fixed", inset:"12% 15%", zIndex:1000, background:"#fff", color:"#151515", padding:"24px", overflow:"auto", boxShadow:"0 0 0 100vmax #0009"}}>
      <h2>Order chat</h2><p>Proposals only. Confirmed changes fill the order form; they do not sign or submit.</p>
      <label>Message <textarea value={text} onChange={e => { setText(e.target.value); setReply(null); }} /></label>
      <button type="button" disabled={busy || !text.trim()} onClick={() => void send()}>{busy ? "Checking…" : "Send"}</button>
      {error && <p role="alert">{error}</p>}
      {reply?.question && <p>{reply.question}</p>}{reply?.unsupported && <p>Not applied: {reply.unsupported}</p>}
      {reply && Object.entries(reply.proposals).map(([key, value]) => <label key={key} style={{display:"block", margin:"12px 0"}}>
        <input type="checkbox" checked={!!selected[key]} onChange={e => setSelected({...selected, [key]:e.target.checked})} /> {labels[key] || key}: {String(current[key] ?? "—")} → {String(value)} · {reply.comparison?.[key]?.relation} · {reply.comparison?.[key]?.effect}
      </label>)}
      {reply && Object.keys(reply.proposals).length > 0 && <button type="button" disabled={snapshot !== currentSnapshot || !Object.values(selected).some(Boolean)} onClick={() => {
        if (snapshot !== JSON.stringify(current)) return;
        apply(Object.fromEntries(Object.entries(reply.proposals).filter(([key]) => selected[key]))); setReply(null); setOpen(false);
      }}>Confirm selected changes</button>}
      {reply && snapshot !== currentSnapshot && <p>Order fields changed. Send the message again before applying.</p>}
      <button type="button" onClick={() => setOpen(false)}>Close</button>
    </div>}
  </>;
}
