import type { Address } from "viem";
import { api, composeOrder, signLocal } from "./engine";
import { approveFork, forkReview, signFork } from "./fork";

export async function submitFork(
  side: "Buy" | "Sell",
  amount: string,
  price: string,
  minSaving: string,
  maxCost: string,
  dex: boolean,
  fallback: boolean,
  onRegister: (id: string) => void,
) {
  if (!window.ethereum) throw Error("Connect a wallet to the local HSK fork.");
  const [owner] = await window.ethereum.request({
    method: "eth_requestAccounts",
  });
  if (!owner) throw Error("Wallet connection required");
  const draft = composeOrder(
    {
      side: side === "Sell" ? "SELL" : "BUY",
      amount,
      price,
      hours: "1",
      timing: "IMMEDIATE",
      allowPartial: false,
      allowDex: dex,
      allowFallback: fallback,
      priority: fallback ? "SPEED" : "SAVINGS",
      fee: maxCost,
      saving: minSaving,
    },
    owner as Address,
  );
  const review = await forkReview(draft);
  if (review.balance < review.required)
    throw Error("Insufficient fork balance");
  const ready =
    review.allowance < review.required
      ? await approveFork(draft, review)
      : review;
  const { signature, digest } = await signLocal(draft.maker, draft);
  const settlementSignature = await signFork(draft, ready);
  onRegister(digest);
  const accepted = await api<{ orderId: string }>("/orders", {
    order: draft,
    signature,
    settlementSignature,
  });
  if (accepted.orderId !== digest) throw Error("Order digest mismatch");
  return digest;
}
