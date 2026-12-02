const { createRequire } = require("node:module");
const { resolve } = require("node:path");
const fromFrontend = createRequire(resolve(__dirname, "../../frontend/package.json"));
const { test, expect } = fromFrontend("@playwright/test");
const { registerOnce, resolveSaved } = require("../../frontend/src/signedPayload.ts");

function memory() {
  const m = new Map();
  return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k) };
}

// A lost POST response: the server stored the order, the client saw an error.
test("a lost POST response never signs or creates a second order", async ({ request }) => {
  const server = new Map();
  let signs = 0, posts = 0, lose = true;
  const io = {
    key: "hsk-fork-unresolved",
    storage: memory(),
    exists: async (d) => server.has(d),
    post: async (body) => {
      posts++;
      server.set(body.digest, body);
      if (lose) { lose = false; throw Error("response lost"); }
      return { orderId: body.digest };
    },
  };
  const sign = async () => {
    signs++;
    const digest = "0x" + String(signs).padStart(64, "0");
    return { digest, body: { digest, order: { nonce: String(Math.random()) }, signature: "0xaa" } };
  };
  await expect(registerOnce(io, sign)).rejects.toThrow("response lost");
  expect(io.storage.getItem(io.key)).not.toBeNull(); // saved before the POST
  const digest = await registerOnce(io, sign); // retry
  expect(signs).toBe(1);
  expect(server.size).toBe(1);
  expect(digest).toBe("0x" + "1".padStart(64, "0"));
  expect(posts).toBe(1); // the server already had it: nothing was resent
  expect(io.storage.getItem(io.key)).toBeNull();
});

test("an unreceived POST is resent with identical bytes after a reload", async () => {
  const server = new Map(), storage = memory(), seen = [];
  const io = {
    key: "k", storage,
    exists: async (d) => server.has(d),
    post: async (body) => { seen.push(JSON.stringify(body)); if (seen.length === 1) throw Error("network down"); server.set(body.digest, body); return { orderId: body.digest }; },
  };
  let signs = 0;
  const sign = async () => { signs++; return { digest: "0x" + "2".repeat(64), body: { digest: "0x" + "2".repeat(64), order: { n: 1 }, signature: "0xbb" } }; };
  await expect(registerOnce(io, sign)).rejects.toThrow("network down");
  expect(await resolveSaved(io)).toBe("0x" + "2".repeat(64)); // "reload": resolve without signing
  expect(signs).toBe(1);
  expect(seen).toHaveLength(2);
  expect(seen[1]).toBe(seen[0]);
  expect(server.size).toBe(1);
});
