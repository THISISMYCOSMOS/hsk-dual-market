import { useEffect, useRef, useState } from "react";
import { formatUnits } from "viem";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import { LocalOrderForm } from "./LocalOrder";
import { api, type LocalOrder } from "./engine";
import { preorderError, preorderExpiry } from "./preorderText";
import { useWallet } from "./wallet";
import type { Result } from "./DualMarket";
import "./institutional-order-book.css";
import "./preorder-history.css";

let demoSigner: ReturnType<typeof privateKeyToAccount> | undefined;

export function RetailPreorder({
  side,
  amount,
  remember,
  assistantHost,
  trackedOrderId,
}: {
  side: "Buy" | "Sell";
  amount: string;
  remember: (id: string) => void;
  assistantHost?: HTMLElement | null;
  trackedOrderId?: string;
}) {
  const wallet = useWallet();
  const [mode, setMode] = useState("");
  useEffect(() => {
    api<{ mode: string }>("/agent/status")
      .then((r) => {
        setMode(r.mode);
        if (r.mode === "MOCK") {
          demoSigner ??= privateKeyToAccount(generatePrivateKey());
        }
      })
      .catch(() => {});
  }, []);
  const signer = mode === "MOCK" && !wallet.account ? demoSigner : undefined;
  return (
    <section className="preorder-form" aria-label="Retail pre-order">
      <button className="outline" onClick={() => void wallet.toggle()}>
        {wallet.account
          ? wallet.account.slice(0, 8) + "… · Disconnect"
          : "Connect wallet"}
      </button>
      {mode === "MOCK" && (
        <small>{signer ? "Local account" : "Local order book"}</small>
      )}
      {mode === "FORK" && <small>Local fork · chain 31337</small>}
      {wallet.error && <p role="alert">{preorderError(wallet.error)}</p>}
      <LocalOrderForm
        account={wallet.account ?? signer?.address ?? null}
        chain={signer ? 31337 : wallet.chain}
        demoSigner={signer}
        onRegistered={remember}
        assistantHost={assistantHost}
        trackedOrderId={trackedOrderId}
        preorder={{ side: side === "Sell" ? "SELL" : "BUY", amount }}
      />
    </section>
  );
}

type SharedFills = {
  remainingQuantity: string;
  filledQuantity: string;
  fills: {
    price: string;
    quantity: string;
    notional: string;
    timestamp: number;
  }[];
};

type ReservationSummary = {
  status: string;
  expiry: number;
  limitPrice: string;
};

export type PrivateReservation = ReservationSummary &
  (
    | (SharedFills & {
        result: Pick<Result, "side" | "asset" | "unit" | "amount">;
      })
    | { remainingQuantity?: never; result: Result }
  );
type Row = {
  status: string;
  side: string;
  quantity: string;
  asset: string;
  unit: string;
  expiry: number;
  limit: string;
  remaining?: string;
  netSaving?: string;
  mock?: boolean;
  result?: Result;
  shared?: SharedFills;
};
type Receipt = {
  status: string;
  order: LocalOrder;
  remaining: string;
  netSavingMicroUSDT?: string | null;
  fillKind?: string | null;
};

const privateReceiptPath = "/engine/institutional/preorders";

async function privateReceipt(
  id: string,
  signal: AbortSignal,
  cancel = false,
): Promise<Row> {
  const response = await fetch(privateReceiptPath + (cancel ? "/cancel" : ""), {
    method: cancel ? "POST" : "GET",
    cache: "no-store",
    credentials: "omit",
    redirect: "error",
    headers: { Authorization: "Bearer " + id },
    signal,
  });
  if (!response.ok) throw Error("Private receipt unavailable");
  const receipt = (await response.json()) as PrivateReservation;
  const { status, expiry, limitPrice, result } = receipt;
  const row = {
    status,
    expiry,
    side: result.side,
    asset: result.asset,
    unit: result.unit,
    quantity: String(result.amount),
    limit: limitPrice,
  };
  if (receipt.remainingQuantity === undefined) {
    return { ...row, result: receipt.result };
  }
  const { remainingQuantity, filledQuantity, fills } = receipt;
  return { ...row, shared: { remainingQuantity, filledQuantity, fills } };
}

async function read(
  id: string,
  institution: boolean,
  signal: AbortSignal,
): Promise<Row> {
  if (institution) return privateReceipt(id, signal);
  const { status, order, remaining, netSavingMicroUSDT, fillKind } = await api<Receipt>(
    "/orders/" + id,
    undefined,
    signal,
  );
  const quantity = formatUnits(BigInt(order.fixedAmount), 18);
  return {
    status,
    side: order.kind === "EXACT_IN" ? "Sell" : "Buy",
    asset: "WHSK",
    unit: "USDT",
    quantity,
    limit: (
      Number(formatUnits(BigInt(order.limitAmount), 6)) / Number(quantity)
    ).toLocaleString("en-US", { maximumSignificantDigits: 9 }),
    expiry: Number(order.expiry),
    netSaving: netSavingMicroUSDT
      ? formatUnits(BigInt(netSavingMicroUSDT), 6)
      : undefined,
    remaining: formatUnits(BigInt(remaining), 18),
    mock: fillKind === "MOCK",
  };
}

const labels: Record<string, string> = {
  OPEN: "Pending",
  FILLED: "Filled",
  EXPIRED: "Expired",
  RESERVED: "Matching",
  PENDING_CONFIRMATION: "Confirming",
  CANCELLED: "Cancelled",
  CANCEL_PENDING: "Cancelling",
  CANCEL_FAILED: "Cancel failed",
  UNFILLED: "Unfilled",
};

function OrderDetails({ row }: { row: Row }) {
  const legacyFill = row.status === "FILLED" ? row.result : undefined;
  return (
    <details className="receipt-fills">
      <summary>Order details</summary>
      <small>
        Limit price · {row.limit} {row.unit} / {row.asset}
      </small>
      <small>Expiry · {preorderExpiry(row.expiry)}</small>
      {legacyFill?.total != null && (
        <small>
          Net savings · {legacyFill.total} {row.unit}
        </small>
      )}
      {legacyFill?.legs.map((leg, index) => (
        <small key={index}>
          {leg.label} · {leg.qty} {row.asset}
        </small>
      ))}
      {row.shared?.fills.map((fill, index) => (
        <small key={`${fill.timestamp}-${index}`}>
          {fill.quantity} {row.asset} at {fill.price} {row.unit} · Total{" "}
          {fill.notional} {row.unit}
        </small>
      ))}
    </details>
  );
}

function RetailOrderDetails({ row, partial }: { row: Row; partial: boolean }) {
  return (
    <>
      <small>
        {row.side === "Sell" ? "Minimum" : "Maximum"} {row.limit} {row.unit} /{" "}
        {row.asset}
      </small>
      {row.status === "OPEN" && (
        <small>Watching for a matching order with positive net savings.</small>
      )}
      {row.netSaving && <small>Net savings · {row.netSaving} USDT</small>}
      {partial && (
        <small>
          {row.remaining} {row.asset} pending
        </small>
      )}
      <small>Expiry · {preorderExpiry(row.expiry)}</small>
    </>
  );
}

export function PreorderHistory({
  ids,
  institution,
  onInstitutionalOrderChange,
}: {
  ids: string[];
  institution: boolean;
  onInstitutionalOrderChange?: () => void;
}) {
  const [rows, setRows] = useState<Record<string, Row>>({});
  const [unavailable, setUnavailable] = useState(false);
  const [revision, setRevision] = useState(0);
  const [cancelState, setCancelState] = useState<
    Record<string, "pending" | "failed" | "idle">
  >({});
  const cancelRequests = useRef(new Map<string, AbortController>());
  const pollGeneration = useRef(0);

  useEffect(() => {
    const requests = cancelRequests.current;
    return () => {
      for (const request of requests.values()) request.abort();
      requests.clear();
    };
  }, [institution]);

  useEffect(() => {
    if (!ids.length) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const completed = new Set<string>();
    async function refresh() {
      const generation = pollGeneration.current;
      const active = ids.filter((id) => !completed.has(id));
      const results = await Promise.allSettled(
        active.map((id) => read(id, institution, controller.signal)),
      );
      // A read started before cancellation can still contain the open order.
      if (controller.signal.aborted || generation !== pollGeneration.current)
        return;
      const updates: Record<string, Row> = {};
      results.forEach((entry, i) => {
        if (entry.status !== "fulfilled") return;
        const row = entry.value,
          id = active[i];
        updates[id] = row;
        if (["FILLED", "EXPIRED", "CANCELLED", "UNFILLED"].includes(row.status))
          completed.add(id);
      });
      setRows((prev) => ({ ...prev, ...updates }));
      setUnavailable(results.some((r) => r.status === "rejected"));
      if (completed.size < ids.length) timer = setTimeout(refresh, 1500);
    }
    void refresh();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [ids, institution, revision]);

  async function cancelOrder(id: string) {
    if (cancelRequests.current.has(id)) return;
    const request = new AbortController();
    cancelRequests.current.set(id, request);
    setCancelState((current) => ({ ...current, [id]: "pending" }));
    try {
      const receipt = await privateReceipt(id, request.signal, true);
      if (request.signal.aborted) return;
      setRows((current) => ({ ...current, [id]: receipt }));
      setCancelState((current) => ({ ...current, [id]: "idle" }));
      onInstitutionalOrderChange?.();
    } catch {
      if (!request.signal.aborted) {
        setCancelState((current) => ({ ...current, [id]: "failed" }));
      }
    } finally {
      if (!request.signal.aborted) {
        cancelRequests.current.delete(id);
        pollGeneration.current += 1;
        setRevision((current) => current + 1);
      }
    }
  }

  const heading = institution ? "Your orders" : "Your conditional orders";
  return (
    <section
      className={
        "result-card standing-book" +
        (institution ? " institutional-order-history" : "")
      }
      aria-label={heading}
    >
      <h2>{heading}</h2>
      {!ids.length && (
        <p className="empty-book">
          {institution ? "No orders yet." : "No conditional orders yet."}
        </p>
      )}
      {unavailable && (
        <small role="alert">Order status unavailable. Retrying…</small>
      )}
      <ul aria-live="polite">
        {ids.map((id) => {
          const row = rows[id];
          if (!row) return <li key={id}>Retrieving order…</li>;
          const filled = row.shared?.filledQuantity;
          const remaining = row.shared?.remainingQuantity;
          const partial = institution
            ? filled != null &&
              filled !== "0" &&
              remaining != null &&
              remaining !== "0"
            : row.status === "OPEN" &&
              row.remaining != null &&
              row.remaining !== row.quantity;
          const canCancel = row.status === "OPEN" && row.shared;
          const closed = row.status === "CANCELLED" || row.status === "EXPIRED";
          const status =
            row.status === "OPEN" && partial
              ? row.shared ? "Partially matched" : "Partially filled"
              : row.status === "FILLED" && row.shared
                ? "Matched"
                : row.status === "FILLED" && row.mock
                  ? "Filled (mock)"
                  : (labels[row.status] ?? row.status);
          return (
            <li key={id}>
              <div>
                <strong>
                  {row.side} {row.quantity} {row.asset}
                </strong>
                <b className={row.status === "FILLED" ? "positive" : ""}>
                  {status}
                </b>
              </div>
              {institution ? (
                <>
                  <small>
                    {row.asset} / {row.unit}
                    {partial && (
                      <>
                        {" "}
                        · {filled} {row.asset} matched · {remaining} {row.asset}{" "}
                        {closed ? "unmatched" : "remaining"}
                      </>
                    )}
                  </small>
                  <div className="receipt-actions">
                    <OrderDetails row={row} />
                    {canCancel && (
                      <button
                        type="button"
                        className="outline receipt-cancel"
                        disabled={cancelState[id] === "pending"}
                        onClick={() => void cancelOrder(id)}
                      >
                        {cancelState[id] === "pending"
                          ? "Cancelling…"
                          : "Cancel order"}
                      </button>
                    )}
                  </div>
                  {canCancel && cancelState[id] === "failed" && (
                    <small role="alert">
                      Could not cancel order. Try again.
                    </small>
                  )}
                </>
              ) : (
                <RetailOrderDetails row={row} partial={partial} />
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
