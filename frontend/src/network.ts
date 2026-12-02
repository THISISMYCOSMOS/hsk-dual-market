import {
  createPublicClient,
  http,
  parseAbi,
  formatUnits,
  parseUnits,
  isAddress,
  type Address,
} from "viem";

export const network = {
  chain: 177,
  whsk: "0xb210d2120d57b758ee163cffb43e73728c471cf1",
  usdt: "0xf1b50ed67a9e2cc94ad3c477779e2d4cbfff9029",
  pool: "0x4ff515761864e7838b0adb8b5b2b8b7a068905dc",
  quoter: "0x603f70466fddbe3f238220b9a74fff419a2bbfdd",
  factory: "0x972ca9d1662f5e029cd18327d29026532e84c742",
} as const;
export const rpc = createPublicClient({
  transport: http(import.meta.env.VITE_HSK_RPC || "https://mainnet.hsk.xyz", {
    timeout: 12000,
    retryCount: 0,
  }),
});
/**
 * Settlement chain the wallet is asked to use. Quotes always stay on HashKey mainnet (177,
 * read-only); only VITE_HSK_SETTLEMENT_CHAIN=133 opts in to the HashKey testnet for settlement.
 */
export const settlementChain: 177 | 133 =
  String(import.meta.env.VITE_HSK_SETTLEMENT_CHAIN || "") === "133" ? 133 : 177;
export function httpUrl(value: unknown) {
  if (typeof value !== "string") return null;
  try {
    const u = new URL(value);
    return u.protocol === "http:" || u.protocol === "https:" ? u.href.replace(/\/$/, "") : null;
  } catch {
    return null;
  }
}
export const testnet = {
  chainId: "0x85",
  chainName: "HashKey Chain Testnet",
  rpcUrls: [httpUrl(import.meta.env.VITE_HSK_TESTNET_RPC) || "https://testnet.hsk.xyz"],
  nativeCurrency: { name: "HSK", symbol: "HSK", decimals: 18 },
} as const;
const erc20 = parseAbi([
  "function decimals() view returns (uint8)",
  "function balanceOf(address) view returns (uint256)",
  "function allowance(address,address) view returns (uint256)",
]);
const quoter = parseAbi([
  "function quoteExactInputSingle((address tokenIn,address tokenOut,uint256 amountIn,uint24 fee,uint160 sqrtPriceLimitX96) p) returns (uint256,uint160,uint32,uint256)",
  "function quoteExactOutputSingle((address tokenIn,address tokenOut,uint256 amount,uint24 fee,uint160 sqrtPriceLimitX96) p) returns (uint256,uint160,uint32,uint256)",
  "function factory() view returns (address)",
]);
export type Side = "SELL" | "BUY";
export type Kind = "EXACT_IN" | "EXACT_OUT";
export function units(value: string, decimals: number) {
  if (
    !/^\d+(\.\d+)?$/.test(value) ||
    (value.split(".")[1]?.length || 0) > decimals ||
    value.length > 90
  )
    throw Error("Enter a quantity with valid token precision.");
  const raw = parseUnits(value, decimals);
  if (raw >= 2n ** 256n) throw Error("Amount exceeds uint256.");
  return raw;
}
export const display = (value: string | null, decimals = 6) =>
  value === null ? "Not measured" : formatUnits(BigInt(value), decimals);
export function pair(side: Side) {
  return side === "SELL"
    ? ([network.whsk, network.usdt] as const)
    : ([network.usdt, network.whsk] as const);
}
export function token(address: string) {
  return address.toLowerCase() === network.whsk ? "WHSK" : "USDT";
}
export const decimals = (address: string) =>
  address.toLowerCase() === network.whsk ? 18 : 6;
export async function quote(side: Side, kind: Kind, input: string) {
  if (import.meta.env.VITE_AGENT_A_PROVIDER === "1") {
    const [a, b] = pair(side);
    const raw = units(input, decimals(kind === "EXACT_IN" ? a : b));
    if (!raw) throw Error("Quantity must be positive.");
    const res = await fetch(
      "/market/quote?" +
        new URLSearchParams({ side, kind, amount: raw.toString() }),
    );
    const q = await res.json();
    if (!res.ok || q.error) throw Error(q.error || "Market quote request failed.");
    if (
      q.source !== "OBSERVED_MAINNET" ||
      q.side !== side ||
      q.kind !== kind ||
      q.tokenIn !== a ||
      q.tokenOut !== b ||
      !/^0x[0-9a-f]{64}$/i.test(q.hash) ||
      !/^\d+$/.test(q.block) ||
      BigInt(q.amountIn) <= 0n ||
      BigInt(q.amountOut) <= 0n ||
      BigInt(kind === "EXACT_IN" ? q.amountIn : q.amountOut) !== raw
    )
      throw Error("Market response mismatch.");
    return {
      source: "OBSERVED_MAINNET",
      side,
      kind,
      tokenIn: a,
      tokenOut: b,
      amountIn: String(q.amountIn),
      amountOut: String(q.amountOut),
      block: String(q.block),
      hash: q.hash as Address,
      at: String(q.at),
    };
  }
  if ((await rpc.getChainId()) !== network.chain)
    throw Error("RPC chain ID mismatch.");
  const block = await rpc.getBlock({ blockTag: "latest" });
  const blockNumber = block.number;
  const [tokenIn, tokenOut] = pair(side);
  const [wi, ui, factory, pool] = await Promise.all([
    ...[network.whsk, network.usdt].map((address) =>
      rpc.readContract({
        blockNumber,
        address,
        abi: erc20,
        functionName: "decimals",
      }),
    ),
    rpc.readContract({
      blockNumber,
      address: network.quoter,
      abi: quoter,
      functionName: "factory",
    }),
    rpc.readContract({
      blockNumber,
      address: network.factory,
      abi: parseAbi([
        "function getPool(address,address,uint24) view returns (address)",
      ]),
      functionName: "getPool",
      args: [tokenIn, tokenOut, 3000],
    }),
  ]);
  if (
    wi !== 18 ||
    ui !== 6 ||
    String(factory).toLowerCase() !== network.factory ||
    String(pool).toLowerCase() !== network.pool
  )
    throw Error("Token or DEX configuration mismatch.");
  const exactIn = kind === "EXACT_IN";
  const amount = units(input, decimals(exactIn ? tokenIn : tokenOut));
  if (amount === 0n) throw Error("Quantity must be positive.");
  const args = { tokenIn, tokenOut, fee: 3000, sqrtPriceLimitX96: 0n };
  const request = { blockNumber, address: network.quoter, abi: quoter };
  const {
    result: [variable],
  } = exactIn
    ? await rpc.simulateContract({
        ...request,
        functionName: "quoteExactInputSingle",
        args: [{ ...args, amountIn: amount }],
      })
    : await rpc.simulateContract({
        ...request,
        functionName: "quoteExactOutputSingle",
        args: [{ ...args, amount }],
      });
  if (
    variable === 0n ||
    (await rpc.getBlock({ blockNumber })).hash !== block.hash
  )
    throw Error("Zero quote or block replacement. Request a new quote.");
  return {
    source: "OBSERVED_MAINNET",
    side,
    kind,
    tokenIn,
    tokenOut,
    amountIn: (exactIn ? amount : variable).toString(),
    amountOut: (exactIn ? variable : amount).toString(),
    block: blockNumber.toString(),
    hash: block.hash,
    at: new Date().toISOString(),
  };
}
export type Quote = Awaited<ReturnType<typeof quote>>;
/** Testnet (133) retail market; must match shared/networks/settlement.json["133"].retailTokens. */
export const testnetMarket = {
  chain: 133,
  whsk: "0xca8aaceec5db1e91b9ed3a344ba026c4a2b3ebf6",
  usdt: "0x23f4b4fe3f83c4d9bb835beaad949d35d8a87640",
} as const;
const testnetRpc = createPublicClient({
  transport: http(testnet.rpcUrls[0], { timeout: 12000, retryCount: 0 }),
});
export async function balances(account: Address, chain: 177 | 133 = 177) {
  const client = chain === 133 ? testnetRpc : rpc;
  const market = chain === 133 ? testnetMarket : network;
  if (!isAddress(account) || (await client.getChainId()) !== chain)
    throw Error("Account or chain verification failed.");
  const blockNumber = await client.getBlockNumber();
  const [h, w, u] = await Promise.all([
    client.getBalance({ address: account, blockNumber }),
    ...[market.whsk, market.usdt].map((address) =>
      client.readContract({
        address,
        blockNumber,
        abi: erc20,
        functionName: "balanceOf",
        args: [account],
      }),
    ),
  ]);
  return [formatUnits(h, 18), formatUnits(w, 18), formatUnits(u, 6)];
}
