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
      if (!window.ethereum) throw Error("주문 소유자의 지갑을 연결하세요.");
      const digest = data.planHash;
      if (typeof digest !== "string" || !isHex(digest) || size(digest) !== 32) throw Error("계획 해시를 확인할 수 없습니다.");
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
      <h3>주문에 대해 질문</h3>
      <label>
        주문 ID (선택)
        <input
          value={order}
          onChange={(e) => setOrder(e.target.value)}
          placeholder="0x…"
        />
      </label>
      {order && <><label>모델 접근 토큰<input type="password" value={token} onChange={e=>setToken(e.target.value)} /></label><label>검토 목적<select value={intent} onChange={e=>setIntent(e.target.value)}><option value="review">체결 계획</option><option value="fees">수수료</option><option value="settlement">정산</option></select></label></>}
      {!order && <label>
        질문
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="왜 직접 매칭하지 않았나요?"
        />
      </label>}
      <button disabled={busy || (!order && !text.trim())} onClick={() => void ask()}>
        판단 근거 조회
      </button>
      {error && <p role="alert">{error}</p>}
      {answer && (
        <div className="review">
          <p>
            {answer.decision && answer.decision + " · "}모델 호출 {answer.llmCalls}회 · {answer.latencyMs} ms{" "}
            {answer.plannerError && "· " + answer.plannerError}
          </p>
          {answer.tools.map((tool, i) => (
            <details key={i} open>
              <summary>{tool.name}</summary>
              <pre>{JSON.stringify(tool.data, null, 2)}</pre>
              {answer.decision === "REVIEW_PLAN" && typeof tool.data.planId === "number" && <button disabled={busy} onClick={()=>void approve(tool.data)}>이 로컬 체결 계획에 서명</button>}
            </details>
          ))}
        </div>
      )}
    </div>
  );
}
