// Mints the short-lived RS256 token the proxy sends to the API (sub = user id).
// Node runtime only: reads the private key from AUTH_API_PRIVATE_KEY or its _PATH.
import { readFile } from "node:fs/promises";

import { importPKCS8, SignJWT, type CryptoKey } from "jose";

const TTL_SECONDS = 120;
let keyPromise: Promise<CryptoKey> | null = null;

async function loadKey(): Promise<CryptoKey> {
  let pem = process.env.AUTH_API_PRIVATE_KEY?.replace(/\n/g, "\n");
  if (!pem && process.env.AUTH_API_PRIVATE_KEY_PATH) {
    pem = await readFile(process.env.AUTH_API_PRIVATE_KEY_PATH, "utf8");
  }
  if (!pem) throw new Error("Set AUTH_API_PRIVATE_KEY or AUTH_API_PRIVATE_KEY_PATH");
  return importPKCS8(pem, "RS256");
}

export async function apiToken(userId: string): Promise<string> {
  keyPromise ??= loadKey().catch((err) => {
    keyPromise = null; // retry on next request instead of caching the failure
    throw err;
  });
  const jwt = new SignJWT({}).setProtectedHeader({ alg: "RS256" }).setSubject(userId);
  if (process.env.AUTH_API_AUDIENCE) jwt.setAudience(process.env.AUTH_API_AUDIENCE);
  return jwt
    .setIssuedAt()
    .setExpirationTime(`${TTL_SECONDS}s`)
    .sign(await keyPromise);
}
