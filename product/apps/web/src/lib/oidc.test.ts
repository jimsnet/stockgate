import { SignJWT, generateKeyPair } from "jose";
import { beforeAll, describe, expect, it, vi } from "vitest";
import type { WebConfig } from "./config";
import {
  buildAuthorizeUrl,
  endSession,
  challengeFor,
  exchangeCode,
  pkcePair,
  refreshTokens,
  safeReturnTo,
  sessionFromTokens,
} from "./oidc";
import type { PublicOrigin } from "./origin";

const config: WebConfig = {
  env: "dev",
  realm: "wms",
  keycloakInternalUrl: "http://keycloak:8080/auth",
  keycloakPublicPath: "/auth",
  clientId: "wms-web",
  clientSecret: "s3cret-value",
  sessionKey: new Uint8Array(32),
  publicHosts: ["localhost"],
  serviceBaseUrl: (s) => `http://svc-${s}:8000`,
};

const origin: PublicOrigin = {
  origin: "https://stockgate.example.test",
  host: "stockgate.example.test",
  hostname: "stockgate.example.test",
  protocol: "https",
  secure: true,
};
const ISSUER = "https://stockgate.example.test/auth/realms/wms";
const TENANT = "00000000-0000-4000-8000-000000000001";

describe("pkce", () => {
  it("matches the RFC 7636 appendix B test vector", () => {
    expect(challengeFor("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")).toBe(
      "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
    );
  });

  it("generates a fresh verifier of sufficient length each time", () => {
    const a = pkcePair();
    const b = pkcePair();
    expect(a.verifier).not.toBe(b.verifier);
    expect(a.verifier.length).toBeGreaterThanOrEqual(43);
    expect(challengeFor(a.verifier)).toBe(a.challenge);
  });
});

describe("safeReturnTo", () => {
  it.each([
    ["/app/inventory", "/app/inventory"],
    ["/app/inventory?sku=1#x", "/app/inventory?sku=1#x"],
    [undefined, "/app/overview"],
    [null, "/app/overview"],
    ["", "/app/overview"],
    ["https://evil.example", "/app/overview"],
    ["//evil.example", "/app/overview"],
    ["/\\evil.example", "/app/overview"],
    ["/%2Fevil.example", "/app/overview"],
    ["/%5cevil.example", "/app/overview"],
    ["javascript:alert(1)", "/app/overview"],
    ["/app/x\r\nSet-Cookie: a=b", "/app/overview"],
    ["/bff/logout", "/app/overview"],
    ["/login", "/app/overview"],
    ["relative/path", "/app/overview"],
    ["/" + "a".repeat(600), "/app/overview"],
  ])("%j -> %s", (input, expected) => {
    expect(safeReturnTo(input)).toBe(expected);
  });
});

describe("authorize and logout URLs", () => {
  it("builds a PKCE authorization request on the public host without secrets", () => {
    const url = new URL(buildAuthorizeUrl(config, origin, { state: "st", nonce: "no", challenge: "ch", locale: "ar" }));
    expect(url.origin + url.pathname).toBe("https://stockgate.example.test/auth/realms/wms/protocol/openid-connect/auth");
    expect(url.searchParams.get("client_id")).toBe("wms-web");
    expect(url.searchParams.get("redirect_uri")).toBe("https://stockgate.example.test/bff/callback");
    expect(url.searchParams.get("code_challenge_method")).toBe("S256");
    expect(url.searchParams.get("ui_locales")).toBe("ar");
    expect(url.toString()).not.toContain("s3cret");
  });

  it("ends the identity-provider session from the server, without putting a token in any URL", async () => {
    const fetchImpl = vi.fn(async () => new Response(null, { status: 204 }));
    const done = await endSession(config, origin, "refresh-1", fetchImpl as unknown as typeof fetch);
    expect(done).toBe(true);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://keycloak:8080/auth/realms/wms/protocol/openid-connect/logout");
    expect(url).not.toContain("refresh");
    expect(Object.fromEntries(new URLSearchParams(init.body as URLSearchParams))).toEqual({
      client_id: "wms-web",
      client_secret: "s3cret-value",
      refresh_token: "refresh-1",
    });
    expect((init.headers as Record<string, string>)["x-forwarded-host"]).toBe("stockgate.example.test");
  });

  it("reports failure instead of throwing when the identity provider cannot be reached", async () => {
    const down = vi.fn(async () => {
      throw new Error("ECONNREFUSED");
    });
    expect(await endSession(config, origin, "r", down as unknown as typeof fetch)).toBe(false);
    const refused = vi.fn(async () => new Response("{}", { status: 400 }));
    expect(await endSession(config, origin, "r", refused as unknown as typeof fetch)).toBe(false);
  });
});

describe("token endpoint calls", () => {
  const ok = { access_token: "a", refresh_token: "r", id_token: "i", expires_in: 600 };

  it("exchanges the code over the internal URL, forwarding the browser's host", async () => {
    const fetchImpl = vi.fn(async () => Response.json(ok));
    await exchangeCode(config, origin, "the-code", "the-verifier", fetchImpl as unknown as typeof fetch);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://keycloak:8080/auth/realms/wms/protocol/openid-connect/token");
    const headers = init.headers as Record<string, string>;
    expect(headers["x-forwarded-host"]).toBe("stockgate.example.test");
    expect(headers["x-forwarded-proto"]).toBe("https");
    const body = new URLSearchParams(init.body as URLSearchParams);
    expect(Object.fromEntries(body)).toEqual({
      client_id: "wms-web",
      client_secret: "s3cret-value",
      grant_type: "authorization_code",
      code: "the-code",
      code_verifier: "the-verifier",
      redirect_uri: "https://stockgate.example.test/bff/callback",
    });
  });

  it("refreshes with the refresh token", async () => {
    const fetchImpl = vi.fn(async () => Response.json(ok));
    await refreshTokens(config, origin, "old-refresh", fetchImpl as unknown as typeof fetch);
    const init = (fetchImpl.mock.calls[0] as unknown as [string, RequestInit])[1];
    const body = new URLSearchParams(init.body as URLSearchParams);
    expect(body.get("grant_type")).toBe("refresh_token");
    expect(body.get("refresh_token")).toBe("old-refresh");
  });

  it("maps an invalid grant to 401 and server trouble to 502", async () => {
    const bad = vi.fn(async () => Response.json({ error: "invalid_grant" }, { status: 400 }));
    await expect(refreshTokens(config, origin, "x", bad as unknown as typeof fetch)).rejects.toMatchObject({
      status: 401,
      code: "invalid_grant",
    });
    const down = vi.fn(async () => new Response("boom", { status: 503 }));
    await expect(refreshTokens(config, origin, "x", down as unknown as typeof fetch)).rejects.toMatchObject({ status: 502 });
  });
});

describe("sessionFromTokens", () => {
  let privateKey: CryptoKey;
  let publicKey: CryptoKey;
  let foreignKey: CryptoKey;
  const NOW = Math.floor(Date.now() / 1000);

  beforeAll(async () => {
    const pair = await generateKeyPair("RS256");
    privateKey = pair.privateKey;
    publicKey = pair.publicKey;
    foreignKey = (await generateKeyPair("RS256")).privateKey;
  });

  async function jwt(claims: Record<string, unknown>, opts: { aud: string; iss?: string; key?: CryptoKey; exp?: number }) {
    return new SignJWT(claims)
      .setProtectedHeader({ alg: "RS256", kid: "k1" })
      .setIssuer(opts.iss ?? ISSUER)
      .setAudience(opts.aud)
      .setSubject("user-1")
      .setIssuedAt(NOW)
      .setExpirationTime(opts.exp ?? NOW + 600)
      .sign(opts.key ?? privateKey);
  }

  async function tokens(over: { id?: Record<string, unknown>; access?: Record<string, unknown>; idOpts?: object; accessOpts?: object } = {}) {
    return {
      id_token: await jwt({ nonce: "n1", email: "op@example.com", name: "Olive Operator", ...over.id }, { aud: "wms-web", ...over.idOpts }),
      access_token: await jwt(
        { tenant_id: TENANT, roles: ["operator", "viewer"], facility_scopes: ["WH-01.*"], preferred_username: "op@example.com", ...over.access },
        { aud: "wms-api", ...over.accessOpts },
      ),
      refresh_token: "refresh-1",
      expires_in: 600,
      refresh_expires_in: 1800,
    };
  }

  // verify(t) checks nonce "n1"; verify(t, undefined) skips the nonce check (as on refresh)
  const verify = (t: Awaited<ReturnType<typeof tokens>>, ...rest: [nonce?: string]) =>
    sessionFromTokens(config, origin, t, {
      nonce: rest.length ? rest[0] : "n1",
      now: NOW,
      keys: publicKey as never,
    });

  it("builds the session from verified tokens", async () => {
    const session = await verify(await tokens());
    expect(session).toMatchObject({
      sub: "user-1",
      username: "op@example.com",
      name: "Olive Operator",
      email: "op@example.com",
      tenantId: TENANT,
      roles: ["operator", "viewer"],
      scopes: ["WH-01.*"],
      refreshToken: "refresh-1",
      refreshExp: NOW + 1800,
      accessExp: NOW + 600,
    });
  });

  it("rejects tokens from another issuer (a different host than the user came in on)", async () => {
    const t = await tokens({ accessOpts: { iss: "http://localhost/auth/realms/wms" } });
    await expect(verify(t)).rejects.toMatchObject({ code: "token_invalid" });
  });

  it("rejects wrong audiences, foreign signing keys and expired tokens", async () => {
    await expect(verify(await tokens({ idOpts: { aud: "someone-else" } }))).rejects.toMatchObject({ code: "token_invalid" });
    await expect(verify(await tokens({ accessOpts: { key: foreignKey } }))).rejects.toMatchObject({ code: "token_invalid" });
    await expect(verify(await tokens({ accessOpts: { exp: NOW - 100 } }))).rejects.toMatchObject({ code: "token_invalid" });
  });

  it("rejects a nonce mismatch", async () => {
    await expect(verify(await tokens(), "different")).rejects.toMatchObject({ code: "nonce_mismatch" });
  });

  it("does not check the nonce on refresh", async () => {
    await expect(verify(await tokens({ id: { nonce: undefined } }), undefined)).resolves.toBeTruthy();
  });

  it("refuses a user without a tenant claim", async () => {
    const t = await tokens({ access: { tenant_id: undefined } });
    await expect(verify(t)).rejects.toMatchObject({ status: 403, code: "tenant_claim_missing" });
  });

  it("treats missing roles/scopes as empty rather than failing", async () => {
    const session = await verify(await tokens({ access: { roles: undefined, facility_scopes: undefined } }));
    expect(session.roles).toEqual([]);
    expect(session.scopes).toEqual([]);
  });
});
