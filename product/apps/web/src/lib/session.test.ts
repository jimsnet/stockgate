import { describe, expect, it } from "vitest";
import {
  CHUNK_SIZE,
  MAX_CHUNKS,
  chunkName,
  joinChunks,
  openJson,
  openSession,
  sealJson,
  sealSession,
  sessionCookieWrites,
  splitIntoChunks,
  toUser,
  type Session,
} from "./session";

const key = new Uint8Array(32).fill(7);
const otherKey = new Uint8Array(32).fill(9);
const NOW = 1_800_000_000;

function session(overrides: Partial<Session> = {}): Session {
  return {
    v: 1,
    sub: "user-1",
    username: "operator@example.com",
    name: "Olive Operator",
    email: "operator@example.com",
    tenantId: "00000000-0000-4000-8000-000000000001",
    roles: ["operator"],
    scopes: ["WH-01.*"],
    accessToken: "access.token.value",
    accessExp: NOW + 300,
    refreshToken: "refresh.token.value",
    refreshExp: NOW + 1800,
    idToken: "id.token.value",
    issuedAt: NOW,
    ...overrides,
  };
}

describe("sealed session", () => {
  it("round-trips", async () => {
    const sealed = await sealSession(session(), key);
    expect(await openSession(sealed, key, NOW)).toEqual(session());
  });

  it("does not leak token text into the cookie value", async () => {
    const sealed = await sealSession(session({ refreshToken: "SECRET-REFRESH-TOKEN" }), key);
    expect(sealed).not.toContain("SECRET-REFRESH-TOKEN");
    expect(Buffer.from(sealed.split(".")[3] ?? "", "base64url").toString()).not.toContain("SECRET");
  });

  it("rejects a different key, tampering, truncation and garbage", async () => {
    const sealed = await sealSession(session(), key);
    expect(await openSession(sealed, otherKey, NOW)).toBeNull();
    const parts = sealed.split(".");
    // the first character: the last one of a base64url block can carry only padding bits
    parts[3] = (parts[3] ?? "").replace(/^./, (c) => (c === "A" ? "B" : "A"));
    expect(await openSession(parts.join("."), key, NOW)).toBeNull();
    expect(await openSession(sealed.slice(0, -10), key, NOW)).toBeNull();
    expect(await openSession("not-a-token", key, NOW)).toBeNull();
    expect(await openSession("", key, NOW)).toBeNull();
  });

  it("rejects a sealed value that is not a session", async () => {
    const sealed = await sealJson({ hello: "world" }, key);
    expect(await openSession(sealed, key, NOW)).toBeNull();
    expect(await openJson(sealed, key)).toEqual({ hello: "world" });
  });

  it("treats a session whose refresh token has expired as signed out", async () => {
    const sealed = await sealSession(session({ refreshExp: NOW - 1 }), key);
    expect(await openSession(sealed, key, NOW)).toBeNull();
  });

  it("exposes no tokens through toUser", () => {
    const user = toUser(session());
    expect(JSON.stringify(user)).not.toMatch(/token/i);
    expect(user.roles).toEqual(["operator"]);
  });
});

describe("cookie chunking", () => {
  it("keeps every chunk under the size limit and rejoins losslessly", () => {
    const token = "x".repeat(CHUNK_SIZE * 2 + 17);
    const chunks = splitIntoChunks(token);
    expect(chunks).toHaveLength(3);
    expect(chunks.every((c) => c.length <= CHUNK_SIZE)).toBe(true);
    const map = new Map(chunks.map((c, i) => [chunkName(i), c]));
    expect(joinChunks((n) => map.get(n))).toBe(token);
  });

  it("stops at a missing chunk instead of returning partial data from a later one", () => {
    const map = new Map([
      [chunkName(0), "aaa"],
      [chunkName(2), "ccc"],
    ]);
    expect(joinChunks((n) => map.get(n))).toBe("aaa");
    expect(joinChunks(() => undefined)).toBeNull();
  });

  it("refuses sessions too large for the cookie budget", () => {
    expect(() => splitIntoChunks("x".repeat(CHUNK_SIZE * MAX_CHUNKS + 1))).toThrow(/too large/);
  });

  it("deletes leftover chunks of a previous, longer session", () => {
    const writes = sessionCookieWrites("short", 1800, [chunkName(0), chunkName(1), chunkName(2), "unrelated"]);
    expect(writes.find((w) => w.name === chunkName(0))).toMatchObject({ value: "short", maxAge: 1800 });
    expect(writes.filter((w) => w.maxAge === 0).map((w) => w.name)).toEqual([chunkName(1), chunkName(2)]);
  });

  it("a real session fits in the budget with room to spare", async () => {
    const big = "a".repeat(1500);
    const sealed = await sealSession(session({ accessToken: big, refreshToken: big, idToken: big }), key);
    expect(splitIntoChunks(sealed).length).toBeLessThanOrEqual(3);
  });
});
