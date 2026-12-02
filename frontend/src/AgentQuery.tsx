import { useState } from "react";
import { isHex, size } from "viem";
import { api } from "./engine";
import { message } from "./wallet";
interface Answer {
  decision?: string;
  llmCalls: number;
  latencyMs: number;
  plannerError: string | null;
  tools: { name: string; data: Record<string, unknown> }[];
}
export function AgentQuery() {
  const [text, setText] = useState(""),
    [token, setToken] = useState(""),
    [intent, setIntent] = useState("review"),
    [order, setOrder] = useState(""),
    [answer, setAnswer] = useState<Answer | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function approve(data: Record<string, unknown>) {
    setBusy(true);
    try {
      if (!window.ethereum) throw Error("Connect the order owner's wallet.");
      const digest = data.planHash;
      if (typeof digest !== "string" || !isHex(digest) || size(digest) !== 32) throw Error("Invalid plan hash.");
      const [account] = await window.ethereum.request({method:"eth_requestAccounts"});
      const signature = await window.ethereum.request({method:"personal_sign", params:[digest, account]});
      const result = await api<{status:string}>("/agent/plans/" + data.planId + "/approve", {signature});
      setAnswer(current => current && {...current, decision: result.status});
    } catch (e) { setError(message(e)); } finally { setBusy(false); }
  }
  async function ask() {
    setBusy(true);
    setError("");
    setAnswer(null);
    try {
      setAnswer(
        order ? await api<Answer>("/agent/review", { intent, orderId: order }, undefined, token) : await api<Answer>("/agent/ask", { text, orderId: null }),
      );
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div>
      <h3>Order review</h3>
      <label>
        Order ID (optional)
        <input
          value={order}
          onChange={(e) => setOrder(e.target.value)}
          placeholder="0x…"
        />
      </label>
      {order && <><label>Model access token<input type="password" value={token} onChange={e=>setToken(e.target.value)} /></label><label>Review focus<select value={intent} onChange={e=>setIntent(e.target.value)}><option value="review">Execution plan</option><option value="fees">Fees</option><option value="settlement">Settlement</option></select></label></>}
      {!order && <label>
        Question
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Why was the order not matched directly?"
        />
      </label>}
      <button disabled={busy || (!order && !text.trim())} onClick={() => void ask()}>
        Review order
      </button>
      {error && <p role="alert">{error}</p>}
      {answer && (
        <div className="review">
          <p>
            {answer.decision && answer.decision + " · "}Model calls {answer.llmCalls} · {answer.latencyMs} ms{" "}
            {answer.plannerError && "· " + answer.plannerError}
          </p>
          {answer.tools.map((tool, i) => (
            <details key={i} open>
              <summary>{tool.name}</summary>
              <pre>{JSON.stringify(tool.data, null, 2)}</pre>
              {answer.decision === "REVIEW_PLAN" && typeof tool.data.planId === "number" && <button disabled={busy} onClick={()=>void approve(tool.data)}>Sign this local execution plan</button>}
            </details>
          ))}
        </div>
      )}
    </div>
  );
}
