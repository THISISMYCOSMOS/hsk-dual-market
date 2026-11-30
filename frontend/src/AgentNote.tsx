import { useEffect, useState } from "react";
import { agentExplain, agentMonitor, sourceLabel } from "./engine";

const open = new Set(["OPEN", "RESERVED", "PENDING_CONFIRMATION"]);

export function AgentNote({ id, status }: { id: string; status: string }) {
  const [line, setLine] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => setLine(""), [status]);

  async function ask() {
    if (busy) return;
    setBusy(true);
    try {
      const result = await (open.has(status) ? agentMonitor(id) : agentExplain(id));
      setLine((result.reason ?? result.text ?? "") + " · " + sourceLabel[result.source]);
    } catch {
      setLine("설명을 가져오지 못했습니다.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button type="button" className="agent-btn" disabled={busy} aria-busy={busy} onClick={() => void ask()}>
        {busy ? "AI 설명…" : "AI 설명"}
      </button>
      {line && <small className="agent-line">{line}</small>}
    </>
  );
}
