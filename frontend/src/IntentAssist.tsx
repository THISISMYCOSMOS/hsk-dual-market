import { useRef, useState } from "react";
import { agentIntent, api, sourceLabel, type IntentDraft } from "./engine";

// Filling the form is a UI step, not a decision: the user decides later by reviewing and signing.
const draftApplied = (traceId: string) => api<{ recorded: boolean }>("/agent/event", { traceId, event: "DRAFT_APPLIED" });

const names: Record<string, string> = {
  side: "방향",
  whskAmount: "수량",
  price: "가격",
  priceRelation: "가격 조건",
  hours: "유효 시간",
  allowPartial: "부분 체결",
};
const labels = {
  side: "Side",
  whskAmount: "Quantity (WHSK)",
  price: "Limit price (USDT/WHSK)",
  hours: "Expiry (hours)",
  allowPartial: "Allow partial fills",
} as const;

// The order form keeps its state internally, so the draft is entered the way a user would:
// through the form's own controls. The user still presses Review order and signs.
function control(form: Element, label: string): HTMLInputElement | HTMLSelectElement | null {
  for (const item of Array.from(form.querySelectorAll("label"))) {
    const text = Array.from(item.childNodes).find((n) => n.nodeType === Node.TEXT_NODE)?.textContent;
    if (text?.trim() === label) return item.querySelector("input, select");
  }
  return null;
}
function enter(el: HTMLInputElement | HTMLSelectElement, value: string) {
  const proto = el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value")?.set?.call(el, value);
  el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
}

function fill(form: Element, draft: IntentDraft): string[] {
  const { fields } = draft;
  const skipped: string[] = [];
  const side = control(form, labels.side) as HTMLSelectElement | null;
  if (side && fields.side) enter(side, fields.side);
  const current = fields.side ?? side?.value;
  const wrongWay =
    fields.price !== null &&
    ((current === "SELL" && fields.priceRelation !== "이상") || (current === "BUY" && fields.priceRelation !== "이하"));
  for (const key of ["whskAmount", "price", "hours"] as const) {
    const value = fields[key];
    const el = control(form, labels[key]);
    if (value === null || !el) continue;
    if (key === "price" && wrongWay) skipped.push(names.price);
    else enter(el, value);
  }
  const partial = control(form, labels.allowPartial) as HTMLInputElement | null;
  if (partial && fields.allowPartial !== null && partial.checked !== fields.allowPartial) partial.click();
  return skipped;
}

export function IntentAssist() {
  const root = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  async function draft() {
    const form = root.current?.previousElementSibling; // the retail order form rendered just above
    if (!form || !text.trim() || busy) return;
    setBusy(true);
    setError("");
    setNote("");
    try {
      const result = await agentIntent(text.trim());
      const skipped = fill(form, result);
      const check = [
        ...result.flagged.map((f) => names[f] ?? f),
        ...result.inferred.map((f) => (names[f] ?? f) + "(추정)"),
        ...skipped.map((f) => f + "(방향 불일치)"),
      ];
      setNote(
        "초안 출처 " +
          sourceLabel[result.source] +
          (result.llmError ? " · LLM 사용 불가, 규칙 결과" : "") +
          (check.length ? " · 확인 필요: " + check.join(", ") : ""),
      );
      void draftApplied(result.traceId).catch(() => {});
    } catch {
      setError("초안을 만들지 못했습니다.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="intent-assist" ref={root}>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        문장으로 입력
      </button>
      {open && (
        <div className="intent-row">
          <input
            type="text"
            aria-label="주문 문장"
            value={text}
            disabled={busy}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void draft();
            }}
            placeholder="WHSK 1,000개 매도, 0.081 USDT 이상, 2시간"
          />
          <button type="button" disabled={busy || !text.trim()} aria-busy={busy} onClick={() => void draft()}>
            {busy ? "만드는 중…" : "초안 만들기"}
          </button>
        </div>
      )}
      {note && <p role="status">{note}</p>}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
