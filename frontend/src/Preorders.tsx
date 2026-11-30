import { useEffect, useState } from "react";
import { formatUnits } from "viem";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import { LocalOrderForm } from "./LocalOrder";
import { api, type LocalOrder } from "./engine";
import { preorderError, preorderExpiry } from "./preorderText";
import { useWallet } from "./wallet";
import type { Result } from "./DualMarket";

let demoSigner: ReturnType<typeof privateKeyToAccount> | undefined;

export function RetailPreorder({
  side,
  amount,
  remember,
}: {
  side: "Buy" | "Sell";
  amount: string;
  remember: (id: string) => void;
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
        <small>
          {signer ? "Demo account · simulated funds" : "Simulated funds"}
        </small>
      )}
      {mode === "FORK" && <small>Local fork · chain 31337</small>}
      {wallet.error && <p role="alert">{preorderError(wallet.error)}</p>}
      <LocalOrderForm
        account={wallet.account ?? signer?.address ?? null}
        chain={signer ? 31337 : wallet.chain}
        demoSigner={signer}
        onRegistered={remember}
        preorder={{ side: side === "Sell" ? "SELL" : "BUY", amount }}
      />
    </section>
  );
}

export type PrivateReservation = {
  status: string;
  expiry: number;
  limitPrice: string;
  result: Result;
};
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
  result?: Result;
};
type Receipt = { status: string; order: LocalOrder; remaining: string; netSavingMicroUSDT?: string | null };

async function read(
  id: string,
  institution: boolean,
  signal: AbortSignal,
): Promise<Row> {
  if (institution) {
    const response = await fetch("/engine/institutional/preorders", {
      headers: { Authorization: "Bearer " + id },
      signal,
    });
    if (!response.ok) throw Error("Private receipt unavailable");
    const { status, expiry, result, limitPrice } =
      (await response.json()) as PrivateReservation;
    return {
      status,
      expiry,
      side: result.side,
      asset: result.asset,
      unit: result.unit,
      quantity: String(result.amount),
      limit: limitPrice,
      result,
    };
  }
  const { status, order, remaining, netSavingMicroUSDT } = await api<Receipt>(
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
    netSaving: netSavingMicroUSDT ? formatUnits(BigInt(netSavingMicroUSDT), 6) : undefined,
    remaining: formatUnits(BigInt(remaining), 18),
  };
}

const amount = (v: number) =>
  v.toLocaleString("en-US", { maximumFractionDigits: 2 });

/** Full-order route comparison (proposal image 05) and direct/residual split (image 06). */
function RouteComparison({
  comparison,
  side,
  unit,
  asset,
  quantity,
}: {
  comparison: NonNullable<Result["routeComparison"]>;
  side: string;
  unit: string;
  asset: string;
  quantity: number;
}) {
  return (
    <div className="route-comparison" role="group" aria-label="Route comparison">
      <small>{side === "Sell" ? "Proceeds" : "Spend"} by route</small>
      {comparison.rows.map((r) => (
        <div
          key={r.route}
          className={"route-row" + (r.selected ? " positive" : "")}
        >
          <span>{r.route}</span>
          <b>
            {amount(r.net)} {unit}
            {r.selected ? " · Selected" : ""}
          </b>
        </div>
      ))}
      {comparison.baseline && comparison.extraVsBaseline != null && (
        <small>
          {side === "Sell" ? "Extra vs " : "Saved vs "}
          {comparison.baseline} alone · +{amount(comparison.extraVsBaseline)}{" "}
          {unit}
        </small>
      )}
      {comparison.externalRequestReductionPct != null && (
        <small>
          Direct {amount(comparison.directQty)} {asset} · Market maker{" "}
          {amount(comparison.marketMakerQty)} {asset} · External request{" "}
          {amount(comparison.externalRequestQty)} of {amount(quantity)} (−
          {comparison.externalRequestReductionPct}%)
        </small>
      )}
      <small>{comparison.note}</small>
    </div>
  );
}

const labels: Record<string, string> = {
  OPEN: "Pending",
  FILLED: "Filled",
  EXPIRED: "Expired",
  RESERVED: "Matching",
  PENDING_CONFIRMATION: "Confirming",
  CANCELLED: "Cancelled",
  UNFILLED: "Unfilled",
};
export function PreorderHistory({
  ids,
  institution,
}: {
  ids: string[];
  institution: boolean;
}) {
  const [rows, setRows] = useState<Record<string, Row>>({});
  const [unavailable, setUnavailable] = useState(false);
  useEffect(() => {
    if (!ids.length) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const completed = new Set<string>();
    async function refresh() {
      const active = ids.filter((id) => !completed.has(id));
      const results = await Promise.allSettled(
        active.map((id) => read(id, institution, controller.signal)),
      );
      if (controller.signal.aborted) return;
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
  }, [ids, institution]);
  return (
    <section
      className="result-card standing-book"
      aria-label="Your conditional orders"
    >
      <h2>Your conditional orders</h2>
      {!ids.length && (
        <p className="empty-book">
          No conditional orders yet.
        </p>
      )}
      {unavailable && (
        <small role="alert">Order status unavailable. Retrying…</small>
      )}
      <ul aria-live="polite">
        {ids.map((id) => {
          const row = rows[id];
          if (!row) return <li key={id}>Retrieving order…</li>;
          const partial =
            row.status === "OPEN" &&
            row.remaining != null &&
            row.remaining !== row.quantity;
          return (
            <li key={id}>
              <div>
                <strong>
                  {row.side} {row.quantity} {row.asset}
                </strong>
                <b className={row.status === "FILLED" ? "positive" : ""}>
                  {partial
                    ? "Partially filled"
                    : (labels[row.status] ?? row.status)}
                </b>
              </div>
              <small>
                {row.side === "Sell" ? "Minimum" : "Maximum"} {row.limit}{" "}
                {row.unit} / {row.asset}
              </small>
              {row.status === "FILLED" && row.result && (
                <>
                  <small>
                    Net savings · {row.result.total ?? "N/A"} {row.unit}
                  </small>
                  <small>
                    {row.result.legs
                      .map(
                        (leg) => leg.label + " · " + leg.qty + " " + row.asset,
                      )
                      .join(" / ")}
                  </small>
                  {row.result.routeComparison && (
                    <RouteComparison
                      comparison={row.result.routeComparison}
                      side={row.side}
                      unit={row.unit}
                      asset={row.asset}
                      quantity={Number(row.quantity)}
                    />
                  )}
                </>
              )}
              {!institution && row.status === "OPEN" && <small>Watching for a matching order with positive net savings.</small>}
              {row.netSaving && <small>Net savings · {row.netSaving} USDT</small>}
              {partial && (
                <small>
                  {row.remaining} {row.asset} pending
                </small>
              )}
              <small>Expiry · {preorderExpiry(row.expiry)}</small>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
