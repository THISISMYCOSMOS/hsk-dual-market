import sodium from "libsodium-wrappers";
import { bytesToHex, keccak256, stringToHex } from "viem";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import type { PrivateKeyAccount } from "viem/accounts";
import { api } from "./engine";

const random = (size: number) =>
  bytesToHex(crypto.getRandomValues(new Uint8Array(size))).slice(2);

export type SignedPrivateLimit = { token: string; ciphertext: string };

export class LimitRejected extends Error {}

export async function submitPrivateLimit({ token, ciphertext }: SignedPrivateLimit) {
  const unavailable = "Order confirmation unavailable. Retry the same submission.";
  let response: Response;
  try {
    response = await fetch("/engine/institutional/preorders", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
      body: JSON.stringify({ ciphertext }),
      signal: AbortSignal.timeout(12000),
    });
  } catch {
    throw Error(unavailable);
  }
  if (!response.headers.get("content-type")?.includes("application/json"))
    throw Error(unavailable);
  const payload = await response.json().catch(() => null);
  if (response.ok && typeof payload?.expiry === "number" && typeof payload?.status === "string") return;
  const rejected = {
    PREORDER_SESSION_REQUIRED: "The order submission session expired. Review the order and submit it again.",
    PRIVATE_PREORDER_REJECTED: "The order was rejected. Review the price, quantity and expiry.",
    ORDER_QUANTITY_OUT_OF_RANGE: "The quantity is outside the trading pair rules.",
    ORDER_PRICE_OFF_TICK: "The price does not match the trading pair tick.",
    ORDER_NOTIONAL_OUT_OF_RANGE: "The order value is outside the trading pair rules.",
  };
  const detail: unknown = payload?.detail;
  if (response.status >= 400 && response.status < 500 && typeof detail === "string" && Object.hasOwn(rejected, detail))
    throw new LimitRejected(rejected[detail as keyof typeof rejected]);
  throw Error(unavailable);
}

export async function preparePrivateLimit({
  asset, quoteCurrency, side, qty, price, hours,
}: {
  asset: string;
  quoteCurrency: string;
  side: "Buy" | "Sell";
  qty: number;
  price: number;
  hours: number;
}): Promise<SignedPrivateLimit> {
  await sodium.ready;
  const signer = privateKeyToAccount(generatePrivateKey());
  if (!Number.isSafeInteger(hours) || hours < 1)
    throw Error("Enter a positive whole number of hours.");
  const session = await api<{
    scope: string;
    token: string;
    publicKey: string;
    mode: string;
    attested: boolean;
  }>("/institutional/sessions", {
    signer: signer.address,
    purpose: "preorder",
  });
  if (
    session.mode !== "Private demo" ||
    session.attested
  )
    throw Error("Unverified execution environment");
  const expiry = Math.floor(Date.now() / 1000) + hours * 3600;
  if (!Number.isFinite(new Date(expiry * 1000).getTime()))
    throw Error("Expiry is outside the supported date range.");
  const order = {
    timing: "LIMIT",
    asset,
    quoteCurrency,
    delivery: "Mock",
    expiry,
    id: random(16),
    maker: "A",
    nonce: random(16),
    peers: ["B", "C", "D", "E"],
    price,
    qty,
    routes: ["Institution", "Market Maker"],
    salt: random(32),
    scope: session.scope,
    side,
  };
  const canonical = JSON.stringify(order, Object.keys(order).sort());
  const digest = keccak256(
    stringToHex("HSK Private FX Intent v3\0" + canonical),
  );
  const signature = await signer.signMessage({ message: { raw: digest } });
  const payload = JSON.stringify({
    order,
    commitment: digest.slice(2),
    signature,
  });
  const ciphertext = sodium.to_hex(
    sodium.crypto_box_seal(payload, sodium.from_hex(session.publicKey)),
  );
  return { token: session.token, ciphertext };
}

export type SettlementContract = {
  chainId: number;
  contract: `0x${string}`;
  asset: `0x${string}`;
  cashToken: `0x${string}`;
};

const mandateTypes = {
  Mandate: [
    { name: "intent", type: "bytes32" },
    { name: "institution", type: "address" },
    { name: "asset", type: "address" },
    { name: "cashToken", type: "address" },
    { name: "buysAsset", type: "bool" },
    { name: "qty", type: "uint256" },
    { name: "limitPrice", type: "uint256" },
    { name: "expiry", type: "uint64" },
    { name: "counterparties", type: "address[]" },
  ],
} as const;

/**
 * The institution's own EIP-712 settlement mandate for one private order. InstitutionalSettlement
 * enforces its limit price, full quantity, expiry and permitted counterparties on-chain, so the
 * operator that relays the transaction cannot change them. `intent` is the order commitment hash
 * the same key signed; the counterparty list follows the backend's canonical order (sorted peers
 * whose venue the order permits; B and C are institutions, D and E market makers).
 */
export async function signSettlementMandate({
  signer, intent, settlement, counterparties, side, qty, price, expiry, peers, routes,
}: {
  signer: PrivateKeyAccount;
  intent: `0x${string}`;
  settlement: SettlementContract;
  counterparties: Record<string, `0x${string}`>;
  side: "Buy" | "Sell";
  qty: number;
  price: number;
  expiry: number;
  peers: string[];
  routes: string[];
}) {
  const venue = (p: string) => (p === "D" || p === "E" ? "Market Maker" : "Institution");
  return signer.signTypedData({
    domain: {
      name: "HSK Institutional Settlement",
      version: "1",
      chainId: settlement.chainId,
      verifyingContract: settlement.contract,
    },
    types: mandateTypes,
    primaryType: "Mandate",
    message: {
      intent,
      institution: signer.address,
      asset: settlement.asset,
      cashToken: settlement.cashToken,
      buysAsset: side === "Buy",
      qty: BigInt(qty),
      limitPrice: BigInt(price),
      expiry: BigInt(expiry),
      counterparties: [...peers]
        .sort()
        .filter((p) => routes.includes(venue(p)))
        .map((p) => counterparties[p]),
    },
  });
}
