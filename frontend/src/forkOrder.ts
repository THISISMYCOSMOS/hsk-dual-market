import { getAddress } from "viem";
import { api, composeOrderTerms, signLocal } from "./engine";
import { approveFork, forkReview, signFork } from "./fork";

export async function submitFork(
  side: "Buy" | "Sell",
  amount: string,
  price: string,
  minSaving: string,
  maxCost: string,
  dex: boolean,
  onRegister: (id: string) => void,
) {
  const terms = composeOrderTerms({
    side: side === "Sell" ? "SELL" : "BUY",
    amount,
    price,
    hours: "1",
    timing: "IMMEDIATE",
    allowPartial: false,
    allowDex: dex,
    allowFallback: false,
    priority: "SAVINGS",
    fee: maxCost,
    saving: minSaving,
  });
  const provider = window.ethereum;
  if (!provider) throw Error("Connect a wallet to the local HSK fork.");
  const chain = await provider.request({ method: "eth_chainId" });
  if (BigInt(chain) !== 31337n) throw Error("Connect a wallet on local chain 31337.");
  const [owner] = await provider.request({ method: "eth_requestAccounts" });
  if (!owner) throw Error("Wallet connection required");
  const draft = { maker: getAddress(owner), ...terms };
  const review = await forkReview(draft);
  if (review.balance < review.required)
    throw Error("Insufficient fork balance");
  const ready =
    review.allowance < review.required
      ? await approveFork(draft, review)
      : review;
  const { signature, digest } = await signLocal(draft.maker, draft);
  const settlementSignature = await signFork(draft, ready);
  const accepted = await api<{ orderId: string }>("/orders", {
    order: draft,
    signature,
    settlementSignature,
  });
  if (accepted.orderId !== digest) throw Error("Order digest mismatch");
  onRegister(digest);
  return digest;
}
