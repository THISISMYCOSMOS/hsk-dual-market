import { getAddress } from "viem";
import { api, composeOrderTerms, signLocal } from "./engine";
import { approveFork, forkReview, ForkWalletError, signFork } from "./fork";
import { registerOnce, resolveSaved, type Io } from "./signedPayload";

const UNRESOLVED = "hsk-fork-unresolved";
const io = (): Io => ({
  key: UNRESOLVED,
  storage: sessionStorage,
  exists: (digest) =>
    api<unknown>("/orders/" + digest).then(
      () => true,
      (e: Error) => {
        if (/Execution API 404/.test(e.message)) return false;
        throw e;
      },
    ),
  post: (body) => api<{ orderId: string }>("/orders", body),
});

/** After a reload: settle a signed order whose POST outcome is unknown. Never signs. */
export const resumeFork = () => resolveSaved(io());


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
  if (!provider) throw new ForkWalletError("Connect an EVM wallet under Local wallet setup to place your order.");
  const chain = await provider.request({ method: "eth_chainId" });
  if (BigInt(chain) !== 31337n) throw new ForkWalletError("Switch your wallet to chain 31337 using the RPC shown in Local wallet setup.");
  const [owner] = await provider.request({ method: "eth_requestAccounts" });
  if (!owner) throw new ForkWalletError("Select a wallet account before signing.");
  // Resolve a previously signed, unresolved order first: it is resent as-is, never re-signed.
  const resumed = await resolveSaved(io());
  if (resumed) {
    onRegister(resumed);
    return resumed;
  }
  const draft = { maker: getAddress(owner), ...terms };
  const review = await forkReview(draft);
  if (review.balance < review.required)
    throw new ForkWalletError("The connected wallet has insufficient " + (side === "Sell" ? "WHSK" : "USDT") + " on this fork. Use a funded local account.");
  const ready =
    review.allowance < review.required
      ? await approveFork(draft, review)
      : review;
  const digest = await registerOnce(io(), async () => {
    const { signature, digest } = await signLocal(draft.maker, draft);
    const settlementSignature = await signFork(draft, ready);
    return { digest, body: { order: draft, signature, settlementSignature } };
  });
  onRegister(digest);
  return digest;
}
