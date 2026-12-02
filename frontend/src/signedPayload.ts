// An order is signed once. The signed bytes are saved before the POST; a lost response is
// resolved by asking the server (GET /orders/{digest}) and, if absent, resending the same bytes.
export type SignedBody = {
  order: unknown;
  signature: string;
  settlementSignature?: string;
};
export type Saved = { digest: string; body: SignedBody };
export type KeyValue = Pick<Storage, "getItem" | "setItem" | "removeItem">;
export type Io = {
  key: string;
  storage: KeyValue;
  exists: (digest: string) => Promise<boolean>;
  post: (body: SignedBody) => Promise<{ orderId: string }>;
};

function load(io: Io): Saved | null {
  const raw = io.storage.getItem(io.key);
  return raw ? (JSON.parse(raw) as Saved) : null;
}

/** Settle a saved, unresolved payload. Never signs. Returns the digest, or null if none is saved. */
export async function resolveSaved(io: Io): Promise<string | null> {
  const saved = load(io);
  if (!saved) return null;
  if (!(await io.exists(saved.digest))) {
    const accepted = await io.post(saved.body);
    if (accepted.orderId !== saved.digest) throw Error("Order digest mismatch");
  }
  io.storage.removeItem(io.key);
  return saved.digest;
}

/** Sign (only when nothing is unresolved), save, then post. */
export async function registerOnce(
  io: Io,
  sign: () => Promise<Saved>,
): Promise<string> {
  const resumed = await resolveSaved(io);
  if (resumed) return resumed;
  const saved = await sign();
  io.storage.setItem(io.key, JSON.stringify(saved));
  const accepted = await io.post(saved.body);
  if (accepted.orderId !== saved.digest) throw Error("Order digest mismatch");
  io.storage.removeItem(io.key);
  return saved.digest;
}
