import { CompactEncrypt, compactDecrypt } from "jose";
import { SESSION_COOKIE } from "./constants";

/**
 * Server-side view of the signed-in user. It is stored only inside an encrypted, HTTP-only cookie:
 * the browser never sees (or can read) the access, refresh or id token.
 */
export interface Session {
  v: 1;
  sub: string;
  username: string | null;
  name: string | null;
  email: string | null;
  tenantId: string;
  roles: string[];
  scopes: string[];
  accessToken: string;
  /** epoch seconds */
  accessExp: number;
  refreshToken: string;
  /** epoch seconds; the session is over when this passes */
  refreshExp: number;
  idToken: string;
  issuedAt: number;
}

/** What client components and pages may know about the user (no tokens). */
export interface SessionUser {
  sub: string;
  username: string | null;
  name: string | null;
  email: string | null;
  tenantId: string;
  roles: string[];
  scopes: string[];
}

export function toUser(session: Session): SessionUser {
  const { sub, username, name, email, tenantId, roles, scopes } = session;
  return { sub, username, name, email, tenantId, roles, scopes };
}

export { SESSION_COOKIE };
/** Stays under the ~4 KB per-cookie limit once name and attributes are added */
export const CHUNK_SIZE = 3600;
export const MAX_CHUNKS = 6;

const ENC = { alg: "dir", enc: "A256GCM" } as const;

export async function sealJson(payload: unknown, key: Uint8Array): Promise<string> {
  return new CompactEncrypt(new TextEncoder().encode(JSON.stringify(payload))).setProtectedHeader(ENC).encrypt(key);
}

export async function openJson<T>(token: string, key: Uint8Array): Promise<T | null> {
  try {
    const { plaintext } = await compactDecrypt(token, key, {
      keyManagementAlgorithms: [ENC.alg],
      contentEncryptionAlgorithms: [ENC.enc],
    });
    return JSON.parse(new TextDecoder().decode(plaintext)) as T;
  } catch {
    return null; // tampered, wrong key, truncated, or not ours
  }
}

function isSession(value: unknown): value is Session {
  if (typeof value !== "object" || value === null) return false;
  const s = value as Record<string, unknown>;
  return (
    s.v === 1 &&
    typeof s.sub === "string" &&
    typeof s.tenantId === "string" &&
    Array.isArray(s.roles) &&
    Array.isArray(s.scopes) &&
    typeof s.accessToken === "string" &&
    typeof s.accessExp === "number" &&
    typeof s.refreshToken === "string" &&
    typeof s.refreshExp === "number" &&
    typeof s.idToken === "string"
  );
}

export async function sealSession(session: Session, key: Uint8Array): Promise<string> {
  return sealJson(session, key);
}

export async function openSession(token: string, key: Uint8Array, nowSeconds: number): Promise<Session | null> {
  const value = await openJson<unknown>(token, key);
  if (!isSession(value)) return null;
  if (value.refreshExp <= nowSeconds) return null; // idle/expired: sign in again
  return value;
}

export function chunkName(index: number): string {
  return `${SESSION_COOKIE}_${index}`;
}

export function splitIntoChunks(token: string): string[] {
  const chunks: string[] = [];
  for (let i = 0; i < token.length; i += CHUNK_SIZE) chunks.push(token.slice(i, i + CHUNK_SIZE));
  if (chunks.length > MAX_CHUNKS) throw new Error("session too large for cookies");
  return chunks;
}

/** Reassembles chunks in order; stops at the first gap. */
export function joinChunks(read: (name: string) => string | undefined): string | null {
  let out = "";
  for (let i = 0; i < MAX_CHUNKS; i++) {
    const part = read(chunkName(i));
    if (part === undefined) break;
    out += part;
  }
  return out === "" ? null : out;
}

export interface CookieWrite {
  name: string;
  value: string;
  maxAge: number;
}

/** Cookie writes for a sealed session, plus deletions for leftover chunks of a previous, longer one. */
export function sessionCookieWrites(
  token: string,
  maxAgeSeconds: number,
  existingNames: Iterable<string>,
): CookieWrite[] {
  const chunks = splitIntoChunks(token);
  const writes: CookieWrite[] = chunks.map((value, i) => ({ name: chunkName(i), value, maxAge: maxAgeSeconds }));
  const keep = new Set(writes.map((w) => w.name));
  for (const name of existingNames) {
    if (name.startsWith(`${SESSION_COOKIE}_`) && !keep.has(name)) writes.push({ name, value: "", maxAge: 0 });
  }
  return writes;
}
