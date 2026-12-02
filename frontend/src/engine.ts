import {
  hashTypedData,
  type Address,
  type Hex,
  type PrivateKeyAccount,
} from "viem";
import { network, units, type Side } from "./network";
const serverCodes = {
  INVALID_LIMIT_PRICE: "The limit price does not work with this quantity. Enter a higher price or a larger quantity.",
};
export async function api<T>(
  path: string,
  body?: unknown,
  signal?: AbortSignal,
  token?: string,
): Promise<T> {
  const r = await fetch("/engine" + path, {
    method: body === undefined ? "GET" : "POST",
    headers:
      body === undefined
        ? {}
        : {
            "Content-Type": "application/json",
            ...(token ? {Authorization: "Bearer " + token} : {}),
          },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  if (!r.ok) {
    const text = await r.text();
    const detail: unknown = r.status === 422 ? (() => { try { return JSON.parse(text)?.detail; } catch { return null; } })() : null;
    if (typeof detail === "string" && Object.hasOwn(serverCodes, detail))
      throw Error(serverCodes[detail as keyof typeof serverCodes]);
    throw Error("Execution API " + r.status + " · " + text.slice(0, 220));
  }
  if (!r.headers.get("content-type")?.includes("application/json"))
    throw Error("Execution API unavailable.");
  return r.json();
}
export const domain = {
  name: "HSK Smart Execution Sandbox",
  version: "0.1",
  chainId: 31337,
  verifyingContract: "0x0000000000000000000000000000000000000001",
} as const;
const fields = (pairs: readonly (readonly [string, string])[]) =>
  pairs.map(([name, type]) => ({ name, type }));
const domainFields = fields([
  ["name", "string"],
  ["version", "string"],
  ["chainId", "uint256"],
  ["verifyingContract", "address"],
]);
const orderFields = fields([
  ["maker", "address"],
  ["tokenIn", "address"],
  ["tokenOut", "address"],
  ["kind", "string"],
  ["fixedAmount", "uint256"],
  ["limitAmount", "uint256"],
  ["nonce", "uint256"],
  ["expiry", "uint256"],
  ["timing", "string"],
  ["allowPartial", "bool"],
  ["allowDex", "bool"],
  ["allowFallback", "bool"],
  ["priority", "string"],
  ["maxCost", "uint256"],
  ["minSaving", "uint256"],
  ["maxServiceFee", "uint256"],
  ["allowAutoExecution", "bool"],
]);
export interface Terms {
  side: Side;
  amount: string;
  price: string;
  hours: string;
  timing: "LIMIT" | "IMMEDIATE";
  allowPartial: boolean;
  allowDex: boolean;
  allowFallback: boolean;
  priority: "SAVINGS" | "SPEED";
  fee: string;
  saving: string;
  serviceFee?: string;
  allowAutoExecution?: boolean;
}
export function composeOrderTerms(t: Terms) {
  const fixed = units(t.amount, 18),
    rate = units(t.price, 18);
  const denominator = 10n ** 30n; // WHSK raw * USDT/WHSK with 18 decimals -> micro-USDT.
  const selling = t.side === "SELL";
  const limit = selling
    ? (fixed * rate + denominator - 1n) / denominator
    : (fixed * rate) / denominator;
  if (
    limit <= 0n ||
    limit >= 2n ** 256n ||
    fixed === 0n ||
    !/^\d+$/.test(t.hours) ||
    BigInt(t.hours) < 1n ||
    BigInt(t.hours) > 8760n
  )
    throw Error("Invalid quantity, price or expiry.");
  if (t.allowFallback && !t.allowDex)
    throw Error("DEX fallback requires DEX permission.");
  const nonce = Array.from(crypto.getRandomValues(new Uint8Array(16)), (v) =>
    v.toString(16).padStart(2, "0"),
  ).join("");
  return {
    tokenIn: selling ? network.whsk : network.usdt,
    tokenOut: selling ? network.usdt : network.whsk,
    kind: selling ? "EXACT_IN" : "EXACT_OUT",
    fixedAmount: fixed.toString(),
    limitAmount: limit.toString(),
    nonce: BigInt("0x" + nonce).toString(),
    expiry: (
      BigInt(Math.floor(Date.now() / 1000)) +
      BigInt(t.hours) * 3600n
    ).toString(),
    timing: t.timing,
    allowPartial: t.allowPartial,
    allowDex: t.allowDex,
    allowFallback: t.allowFallback,
    priority: t.priority,
    maxServiceFee: units(t.serviceFee ?? "0", 6).toString(),
    allowAutoExecution: t.allowAutoExecution ?? true,
    maxCost: units(t.fee, 6).toString(),
    minSaving: units(t.saving, 6).toString(),
  };
}
export function composeOrder(t: Terms, maker: Address) {
  return { maker, ...composeOrderTerms(t) };
}
export type LocalOrder = ReturnType<typeof composeOrder>;
export async function signLocal(
  account: Address,
  orderOrId: LocalOrder | Hex,
  demoSigner?: PrivateKeyAccount,
) {
  const provider = window.ethereum;
  if (!provider && !demoSigner) throw Error("Connect a wallet.");
  async function verify() {
    if (demoSigner) {
      if (demoSigner.address !== account) throw Error("Local account changed");
      return;
    }
    const [chain, accounts] = await Promise.all([
      provider!.request({ method: "eth_chainId" }),
      provider!.request({ method: "eth_accounts" }),
    ]);
    if (
      BigInt(chain) !== 31337n ||
      accounts[0]?.toLowerCase() !== account.toLowerCase()
    )
      throw Error("Account or network changed. Switch to local chain 31337.");
  }
  await verify();
  const cancel = typeof orderOrId === "string";
  const primaryType = cancel ? "Cancel" : "SandboxOrder";
  const message = cancel ? { orderId: orderOrId } : orderOrId;
  const types = {
    [primaryType]: cancel ? fields([["orderId", "bytes32"]]) : orderFields,
    EIP712Domain: domainFields,
  };
  const payload = { domain, primaryType, message, types };
  const server = await api<typeof payload>(
    cancel
      ? "/orders/" + orderOrId + "/cancel-typed-data"
      : "/orders/typed-data",
    cancel ? undefined : orderOrId,
  );
  if (
    server.primaryType !== primaryType ||
    hashTypedData(server) !== hashTypedData(payload)
  )
    throw Error("Signing domain or order terms differ from the reviewed order.");
  await verify();
  const signature = demoSigner
    ? await demoSigner.signTypedData(payload)
    : await provider!.request({
        method: "eth_signTypedData_v4",
        params: [account, JSON.stringify(payload)],
      });
  await verify();
  return { signature, digest: hashTypedData(payload) };
}
