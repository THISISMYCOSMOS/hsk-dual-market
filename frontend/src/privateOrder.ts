import sodium from "libsodium-wrappers";
import { bytesToHex, keccak256, stringToHex } from "viem";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import { api, resultHeaders } from "./engine";
import type { PrivateReservation } from "./Preorders";
import type { Result } from "./DualMarket";

const random = (size: number) =>
  bytesToHex(crypto.getRandomValues(new Uint8Array(size))).slice(2);

export async function privateOrder(
  asset: string,
  quoteCurrency: string,
  side: string,
  qty: number,
  scenario: string,
  price: number,
  rfq: boolean,
  peers: string[],
  routes: string[],
  hours: number,
  requireAttestation: boolean,
  delivery = "Mock",
  executionCode = "",
  onPending?: (token: string, result: Result) => void,
  sample = 0,
  preview = false,
  reserve?: (token: string) => void,
  resultDeadline?: number,
) {
  await sodium.ready;
  const signer = privateKeyToAccount(generatePrivateKey());
  if (
    !peers.length ||
    !routes.length
  )
    throw Error("Check permitted counterparties and routes.");
  if (!Number.isSafeInteger(hours) || hours < 1)
    throw Error("Enter a positive whole number of hours.");
  const session = await api<{
    scope: string;
    token: string;
    publicKey: string;
    expires: number;
    mode: string;
    attested: boolean;
  }>("/institutional/sessions", {
    signer: signer.address,
    scenario,
    requireAttestation,
    sample,
    purpose: reserve
      ? "preorder"
      : preview
        ? "preview"
        : delivery === "Mock"
          ? "single-order"
          : "trading",
  });
  if (
    requireAttestation ||
    session.mode !== "Simulated TEE" ||
    session.attested
  )
    throw Error("Unverified execution environment");
  const expiry = reserve ? Math.floor(Date.now() / 1000) + hours * 3600 : session.expires;
  if (!Number.isFinite(new Date(expiry * 1000).getTime()))
    throw Error("Expiry is outside the supported date range.");
  const order = {
    ...(reserve ? { timing: "LIMIT" } : {}),
    asset,
    quoteCurrency,
    delivery,
    expiry,
    id: random(16),
    maker: "A",
    nonce: random(16),
    peers: [...peers].sort(),
    price,
    qty,
    rfq:
      rfq && routes.includes("Market Maker")
        ? ["D", "E"].filter((p) => peers.includes(p))
        : [],
    routes: [...routes].sort(),
    salt: random(32),
    scope: session.scope,
    side,
  };
  const canonical = JSON.stringify(order, Object.keys(order).sort());
  const digest = keccak256(
    stringToHex("HSK Private FX Intent v2\0" + canonical),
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
  const path = reserve
    ? "/engine/institutional/preorders"
    : "/engine/institutional/route";
  const options = {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...resultHeaders(resultDeadline),
      Authorization: "Bearer " + session.token,
      ...(executionCode ? { "X-Execution-Code": executionCode } : {}),
    },
    body: JSON.stringify({ ciphertext }),
  };
  const response = await fetch(path, options).catch((error) => {
    if (reserve) return fetch(path, options);
    throw error;
  });
  if (!response.ok) throw Error("Private order rejected");
  if (reserve) {
    const receipt = (await response.json()) as PrivateReservation;
    reserve(session.token);
    return receipt.result;
  }
  const result = (await response.json()) as Result;
  if (result.status === "Submitting") onPending?.(session.token, result);
  return result;
}
