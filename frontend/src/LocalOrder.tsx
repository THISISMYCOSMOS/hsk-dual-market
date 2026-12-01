import { useState, useRef, useEffect } from "react";
import type { Address, PrivateKeyAccount } from "viem";
import {
  api,
  composeOrder,
  signLocal,
  type LocalOrder as Order,
  sourceLabel,
  type AgentSource,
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
  source?: AgentSource;
  flagged?: string[];
  inferred?: string[];
}
const needsCheck = (i: Intent) => [
  ...new Set([...(i.flagged ?? []), ...(i.inferred ?? [])]),
];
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
  const label = (english: string, korean: string) =>
    preorder ? english : korean;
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
        label(
          "Connect a wallet on local chain 31337.",
          "로컬 체인 31337 지갑을 연결하세요.",
        ),
      );
    const service = await api<{ mode: string; broadcastEnabled: boolean }>(
      "/agent/status",
    );
    if (!(
      (service.mode === "MOCK" && !service.broadcastEnabled) ||
      (service.mode === "FORK" && service.broadcastEnabled)
    ))
      throw Error(
        label(
          "Connect to a local mock or fork service.",
          "로컬 MOCK 또는 FORK 백엔드 필요",
        ),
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
        label(
          "Check your account, network and order expiry.",
          "계정·체인·만료를 다시 확인하세요.",
        ),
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
        label(
          "Order ID mismatch. Check your order history before retrying.",
          "주문 ID 불일치 · 주문장 확인 필요",
        ),
      );
    onRegistered?.(result.orderId);
    setStatus(preorder ? "Order submitted." : "등록됨 · " + result.orderId);
    setDraft(null);
  }
  const number = (
    key: "amount" | "price" | "hours" | "fee" | "saving",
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
        {number("fee", label("Maximum cost (USDT)", "최대 비용 (USDT)"))}
        {number(
          "saving",
          label("Minimum savings (USDT)", "최소 절감액 (USDT)"),
        )}
        <label>
          {label("Priority", "체결 우선순위")}
          <select
            value={terms.priority}
            onChange={(e) =>
              update("priority", e.target.value as Terms["priority"])
            }
          >
            <option value="SAVINGS">{label("Savings", "비용 절감")}</option>
            <option value="SPEED">{label("Speed", "빠른 체결")}</option>
          </select>
        </label>
      </div>
      <div className="checks">
        {(
          [
            ["allowPartial", label("Allow partial fills", "부분 체결 허용")],
            [
              "allowDex",
              label("Route remaining quantity to DEX", "잔량 DEX 허용"),
            ],
            ["allowFallback", label("Allow DEX fallback", "DEX fallback 허용")],
          ] as const
        ).filter(([key]) => !preorder || key !== "allowFallback").map(([key, label]) => (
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
            <h2>로컬 서명 주문</h2>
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
            샌드박스 주문은 지갑 서명 후 Agent B 주문장에 저장됩니다.{" "}
            {mode === "FORK"
              ? "포크에서는 정책과 정산 주문에 각각 서명하며, 실제 HSKSwap 포크와 모의 비용 상한을 사용합니다."
              : "MOCK 모드는 모의 잔액을 사용합니다."}
          </p>
        </>
      )}
      <fieldset disabled={working} style={{ border: 0, padding: 0, margin: 0 }}>
        {!preorder && (
          <>
            <label>
              자연어 주문 초안
              <textarea
                value={text}
                onChange={(e) => {
                  setText(e.target.value);
                  setIntent(null);
                }}
                placeholder="WHSK 1,000개를 0.081 USDT 이상에 팔고 싶어."
              />
            </label>
            <button
              disabled={!text.trim()}
              onClick={() =>
                void request(async () => {
                  setIntent(await api<Intent>("/agent/intent", { text }));
                })
              }
            >
              조건 추출
            </button>
            {intent && (
              <div className="review">
                <p>
                  {[
                    intent.side,
                    intent.whskAmount && intent.whskAmount + " WHSK",
                    intent.price &&
                      intent.price + " USDT " + intent.priceRelation,
                    intent.hours && intent.hours + "시간",
                    intent.allowPartial && "부분 체결 허용",
                  ]
                    .filter(Boolean)
                    .join(" · ") || "인식된 조건 없음"}{" "}
                  · {sourceLabel[intent.source ?? "rule"]} · LLM 호출{" "}
                  {intent.llmCalls}건
                </p>
                {needsCheck(intent).length > 0 && (
                  <p>확인 필요: {needsCheck(intent).join(", ")}</p>
                )}
                <button
                  onClick={() => {
                    const side = intent.side || terms.side;
                    if (
                      intent.price &&
                      ((side === "SELL" && intent.priceRelation !== "이상") ||
                        (side === "BUY" && intent.priceRelation !== "이하"))
                    ) {
                      setError(
                        "가격 한도 방향과 주문 방향이 일치하지 않습니다.",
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
                  인식된 조건 적용
                </button>
              </div>
            )}
          </>
        )}
        <div className="fields" style={{ marginTop: 15 }}>
          <label>
            {label("Side", "로컬 주문 방향")}
            <select
              value={terms.side}
              onChange={(e) => update("side", e.target.value as Terms["side"])}
            >
              <option value="SELL">{label("Sell", "매도 · EXACT_IN")}</option>
              <option value="BUY">{label("Buy", "매수 · EXACT_OUT")}</option>
            </select>
          </label>
          {!preorder && (
            <label>
              주문 시점
              <select
                value={terms.timing}
                onChange={(e) =>
                  update("timing", e.target.value as Terms["timing"])
                }
              >
                <option value="LIMIT">사전 주문</option>
                <option value="IMMEDIATE">즉시 주문</option>
              </select>
            </label>
          )}
          {number("amount", label("Quantity (WHSK)", "WHSK 수량"))}
          {number(
            "price",
            label("Limit price (USDT/WHSK)", "한도 가격 (USDT/WHSK)"),
          )}
          {number("hours", label("Expiry (hours)", "유효 시간"))}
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
          {label("Review order", "서명 조건 검토")}
        </button>
        {draft && (
          <div className="review">
            <strong>
              {preorder && (draft.kind === "EXACT_IN" ? "Sell " : "Buy ")}
              {display(draft.fixedAmount, 18)} WHSK ·{" "}
              {!preorder && draft.kind + " · "}
              {draft.kind === "EXACT_IN"
                ? label("Receive at least", "최소 수령")
                : label("Pay at most", "최대 지출")}{" "}
              {display(draft.limitAmount)} USDT
            </strong>
            <p>
              {preorder
                ? "Expires " + preorderExpiry(Number(draft.expiry))
                : `만료 ${new Date(Number(draft.expiry) * 1000).toISOString()} · ${draft.priority} · ${draft.timing}`}
            </p>
            <details>
              <summary>{label("Signing details", "전체 서명 필드")}</summary>
              <pre>{JSON.stringify(draft, null, 2)}</pre>
            </details>
            {fork && (
              <>
                <p>
                  {label("Settlement contract", "정산 계약")}{" "}
                  {fork.manifest.contract}
                  {!preorder && " · 서명한 지출 한도로 승인"}
                </p>
                <p>
                  {label("Balance", "잔액")}{" "}
                  {display(
                    fork.balance.toString(),
                    draft.kind === "EXACT_IN" ? 18 : 6,
                  )}{" "}
                  / {label("Allowance", "승인")}{" "}
                  {display(
                    fork.allowance.toString(),
                    draft.kind === "EXACT_IN" ? 18 : 6,
                  )}{" "}
                  {draft.kind === "EXACT_IN" ? "WHSK" : "USDT"}
                </p>
                <details>
                  <summary>
                    {label("Settlement terms", "포크 정산 서명 전체 조건")}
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
                    {label("Approve spending limit", "제한된 토큰 승인")}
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
              {label("Sign & place order", "EIP-712 서명 및 등록")}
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
