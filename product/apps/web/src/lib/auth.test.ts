import { beforeEach, describe, expect, it, vi } from "vitest";
import { HttpError, type PublicOrigin } from "./origin";
import type { Session } from "./session";

vi.mock("./oidc", () => ({
  refreshTokens: vi.fn(),
  sessionFromTokens: vi.fn(),
}));

import { clearSession, ensureFresh, readSession, writeSession, type CookieOptions, type CookieStore } from "./auth";
import type { WebConfig } from "./config";
import * as oidc from "./oidc";

const NOW = 1_800_000_000;
const config = { sessionKey: new Uint8Array(32).fill(3) } as unknown as WebConfig;
const origin: PublicOrigin = { origin: "https://h.example", host: "h.example", hostname: "h.example", protocol: "https", secure: true };

function fakeStore(initial: Record<string, string> = {}) {
  const jar = new Map(Object.entries(initial));
  const options = new Map<string, CookieOptions>();
  const store: CookieStore = {
    getAll: () => [...jar].map(([name, value]) => ({ name, value })),
    get: (name) => (jar.has(name) ? { value: jar.get(name)! } : undefined),
    set: (name, value, opts) => {
      options.set(name, opts);
      if (value === "" || opts.maxAge === 0) jar.delete(name);
      else jar.set(name, value);
    },
  };
  return { store, jar, options };
}

function session(over: Partial<Session> = {}): Session {
  return {
    v: 1, sub: "u1", username: "u", name: "U", email: null, tenantId: "t", roles: ["operator"], scopes: ["*"],
    accessToken: "a1", accessExp: NOW + 5, refreshToken: "r1", refreshExp: NOW + 1000, idToken: "i1", issuedAt: NOW - 100,
    ...over,
  };
}

const tokenResponse = { access_token: "a2", refresh_token: "r2", id_token: "i2", expires_in: 600 };

beforeEach(() => {
  vi.mocked(oidc.refreshTokens).mockReset();
  vi.mocked(oidc.sessionFromTokens).mockReset();
});

describe("session cookies", () => {
  it("writes HttpOnly, SameSite=Lax cookies and reads the session back", async () => {
    const { store, options } = fakeStore();
    await writeSession(store, config, session(), true, NOW);
    expect(options.size).toBeGreaterThan(0);
    for (const opts of options.values()) {
      expect(opts).toMatchObject({ httpOnly: true, secure: true, sameSite: "lax", path: "/" });
      expect(opts.maxAge).toBe(1000);
    }
    expect(await readSession(store, config, NOW)).toEqual(session());
  });

  it("is signed out when the cookies are missing, expired or damaged", async () => {
    expect(await readSession(fakeStore().store, config, NOW)).toBeNull();
    const { store, jar } = fakeStore();
    await writeSession(store, config, session(), false, NOW);
    expect(await readSession(store, config, NOW + 2000)).toBeNull();
    jar.set("wms_session_0", "garbage");
    expect(await readSession(store, config, NOW)).toBeNull();
  });

  it("clears every session chunk and leaves other cookies alone", () => {
    const { store, jar } = fakeStore({ wms_session_0: "a", wms_session_1: "b", wms_locale: "ar" });
    clearSession(store, false);
    expect([...jar.keys()]).toEqual(["wms_locale"]);
  });
});

describe("ensureFresh", () => {
  it("leaves a still-valid access token alone", async () => {
    const { store } = fakeStore();
    const result = await ensureFresh(store, config, origin, session({ accessExp: NOW + 300 }), NOW);
    expect(result.refreshed).toBe(false);
    expect(oidc.refreshTokens).not.toHaveBeenCalled();
  });

  it("refreshes a token that is about to expire and stores the new session", async () => {
    vi.mocked(oidc.refreshTokens).mockResolvedValue(tokenResponse);
    vi.mocked(oidc.sessionFromTokens).mockResolvedValue(session({ accessToken: "a2", refreshToken: "r2", accessExp: NOW + 600 }));
    const { store } = fakeStore();
    const result = await ensureFresh(store, config, origin, session(), NOW);
    expect(result.refreshed).toBe(true);
    expect(oidc.refreshTokens).toHaveBeenCalledWith(config, origin, "r1");
    expect((await readSession(store, config, NOW))?.refreshToken).toBe("r2");
  });

  it("ends the session when Keycloak refuses the refresh token", async () => {
    vi.mocked(oidc.refreshTokens).mockRejectedValue(new HttpError(401, "invalid_grant"));
    const { store, jar } = fakeStore({ wms_session_0: "x" });
    await expect(ensureFresh(store, config, origin, session({ refreshToken: "r-bad" }), NOW)).rejects.toMatchObject({
      status: 401,
      code: "session_expired",
    });
    expect(jar.size).toBe(0);
  });

  it("does not sign the user out when Keycloak is merely unavailable", async () => {
    vi.mocked(oidc.refreshTokens).mockRejectedValue(new HttpError(502, "token_endpoint_failed"));
    const { store, jar } = fakeStore({ wms_session_0: "x" });
    await expect(ensureFresh(store, config, origin, session({ refreshToken: "r-down" }), NOW)).rejects.toMatchObject({ status: 502 });
    expect(jar.size).toBe(1);
  });

  it("refuses tokens that belong to a different user", async () => {
    vi.mocked(oidc.refreshTokens).mockResolvedValue(tokenResponse);
    vi.mocked(oidc.sessionFromTokens).mockResolvedValue(session({ sub: "someone-else", accessExp: NOW + 600 }));
    const { store, jar } = fakeStore({ wms_session_0: "x" });
    await expect(ensureFresh(store, config, origin, session({ refreshToken: "r-swap" }), NOW)).rejects.toMatchObject({
      code: "session_expired",
    });
    expect(jar.size).toBe(0);
  });

  it("shares one refresh between concurrent requests", async () => {
    let release: (t: typeof tokenResponse) => void = () => {};
    vi.mocked(oidc.refreshTokens).mockReturnValue(new Promise((resolve) => (release = resolve)));
    vi.mocked(oidc.sessionFromTokens).mockResolvedValue(session({ accessExp: NOW + 600 }));
    const a = ensureFresh(fakeStore().store, config, origin, session({ refreshToken: "r-shared" }), NOW);
    const b = ensureFresh(fakeStore().store, config, origin, session({ refreshToken: "r-shared" }), NOW);
    release(tokenResponse);
    await Promise.all([a, b]);
    expect(oidc.refreshTokens).toHaveBeenCalledTimes(1);
  });
});
