import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./oidc", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./oidc")>();
  return { ...actual, exchangeCode: vi.fn(), refreshTokens: vi.fn(), sessionFromTokens: vi.fn(), endSession: vi.fn() };
});
vi.mock("./bootstrap", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./bootstrap")>();
  return { ...actual, clearBootstrapCache: vi.fn(), loadBootstrap: vi.fn() };
});

import { writeSession, type CookieStore } from "./auth";
import * as bootstrap from "./bootstrap";
import type { WebConfig } from "./config";
import {
  FLOW_COOKIE,
  callbackHandler,
  isSafePath,
  localeHandler,
  loginHandler,
  logoutHandler,
  proxyHandler,
  sessionHandler,
  themeCssHandler,
  type Deps,
} from "./handlers";
import * as oidc from "./oidc";
import { HttpError } from "./origin";
import { openJson, type Session } from "./session";
import { FALLBACK_THEME } from "./theme";

const NOW = 1_800_000_000;
const KEY = new Uint8Array(32).fill(9);
const config = {
  env: "dev",
  realm: "wms",
  keycloakInternalUrl: "http://keycloak:8080/auth",
  keycloakPublicPath: "/auth",
  clientId: "wms-web",
  clientSecret: "shh",
  sessionKey: KEY,
  publicHosts: ["localhost", "stockgate.example.com"],
  serviceBaseUrl: (service: string) => `http://svc-${service}:8000`,
} as unknown as WebConfig;

const deps = (fetchImpl?: typeof fetch): Deps => ({ config, now: () => NOW, fetchImpl });

const session: Session = {
  v: 1, sub: "u1", username: "u", name: "U", email: null, tenantId: "t1", roles: ["operator"], scopes: ["*"],
  accessToken: "access-1", accessExp: NOW + 300, refreshToken: "r1", refreshExp: NOW + 3000, idToken: "idt", issuedAt: NOW - 10,
};

async function sessionCookie(s: Session = session): Promise<string> {
  const jar = new Map<string, string>();
  const store: CookieStore = {
    getAll: () => [...jar].map(([name, value]) => ({ name, value })),
    get: (name) => (jar.has(name) ? { value: jar.get(name)! } : undefined),
    set: (name, value) => void jar.set(name, value),
  };
  await writeSession(store, config, s, false, NOW);
  return [...jar].map(([k, v]) => `${k}=${v}`).join("; ");
}

const H = { "x-forwarded-host": "localhost", "x-forwarded-proto": "http" };
function req(path: string, init: RequestInit & { headers?: Record<string, string> } = {}) {
  return new Request(`http://web:3000${path}`, { ...init, headers: { ...H, ...init.headers } });
}

function setCookies(response: Response): Map<string, string> {
  const out = new Map<string, string>();
  for (const line of response.headers.getSetCookie()) {
    const [pair] = line.split(";");
    const i = pair!.indexOf("=");
    out.set(pair!.slice(0, i), pair!.slice(i + 1));
  }
  return out;
}

beforeEach(() => {
  vi.mocked(oidc.exchangeCode).mockReset();
  vi.mocked(oidc.sessionFromTokens).mockReset();
  vi.mocked(oidc.refreshTokens).mockReset();
  vi.mocked(oidc.endSession).mockReset();
});

describe("login", () => {
  it("sends the browser to Keycloak on the public host with PKCE and a sealed one-time flow cookie", async () => {
    const response = await loginHandler(req("/bff/login?return_to=/app/inventory"), deps());
    expect(response.status).toBe(302);
    const target = new URL(response.headers.get("location")!);
    expect(target.origin + target.pathname).toBe("http://localhost/auth/realms/wms/protocol/openid-connect/auth");
    expect(target.searchParams.get("code_challenge_method")).toBe("S256");
    expect(target.searchParams.get("client_id")).toBe("wms-web");

    const flowToken = setCookies(response).get(FLOW_COOKIE)!;
    const flow = await openJson<{ state: string; nonce: string; returnTo: string }>(flowToken, KEY);
    expect(flow).toMatchObject({ returnTo: "/app/inventory" });
    expect(target.searchParams.get("state")).toBe(flow!.state);
    expect(target.searchParams.get("nonce")).toBe(flow!.nonce);
    expect(response.headers.get("set-cookie")).toMatch(/HttpOnly/i);
    expect(response.headers.get("set-cookie")).toMatch(/Path=\/bff/);
  });

  it("does not redirect to external return targets", async () => {
    const response = await loginHandler(req("/bff/login?return_to=https://evil.example/"), deps());
    const flow = await openJson<{ returnTo: string }>(setCookies(response).get(FLOW_COOKIE)!, KEY);
    expect(flow!.returnTo).toBe("/app/overview");
  });

  it("skips Keycloak when already signed in", async () => {
    const response = await loginHandler(req("/bff/login", { headers: { cookie: await sessionCookie() } }), deps());
    expect(response.headers.get("location")).toBe("http://localhost/app/overview");
  });

  it("refuses unknown hosts", async () => {
    await expect(
      loginHandler(req("/bff/login", { headers: { "x-forwarded-host": "evil.example" } }), deps()),
    ).rejects.toBeInstanceOf(HttpError);
  });
});

describe("callback", () => {
  async function startFlow() {
    const response = await loginHandler(req("/bff/login?return_to=/app/qc"), deps());
    const token = setCookies(response).get(FLOW_COOKIE)!;
    const flow = (await openJson<{ state: string }>(token, KEY))!;
    return { cookie: `${FLOW_COOKIE}=${token}`, state: flow.state };
  }

  it("creates the session and returns the user to where they were going", async () => {
    const { cookie, state } = await startFlow();
    vi.mocked(oidc.exchangeCode).mockResolvedValue({ access_token: "a" } as never);
    vi.mocked(oidc.sessionFromTokens).mockResolvedValue(session);
    const response = await callbackHandler(req(`/bff/callback?code=abc&state=${state}`, { headers: { cookie } }), deps());
    expect(response.headers.get("location")).toBe("http://localhost/app/qc");
    const cookies = setCookies(response);
    expect([...cookies.keys()]).toEqual(expect.arrayContaining(["wms_session_0", FLOW_COOKIE]));
    expect(cookies.get(FLOW_COOKIE)).toBe(""); // one-time use
    expect(oidc.exchangeCode).toHaveBeenCalledWith(config, expect.anything(), "abc", expect.any(String), undefined);
  });

  it.each([
    ["a wrong state", (s: string) => `code=abc&state=${s}x`, "state_mismatch"],
    ["no state", () => "code=abc", "state_mismatch"],
    ["no code", (s: string) => `state=${s}`, "invalid_callback"],
    ["an identity provider error", (s: string) => `error=access_denied&state=${s}`, "access_denied"],
  ])("rejects %s", async (_label, query, code) => {
    const { cookie, state } = await startFlow();
    const response = await callbackHandler(req(`/bff/callback?${query(state)}`, { headers: { cookie } }), deps());
    expect(response.headers.get("location")).toBe(`http://localhost/login?error=${code}`);
    expect(oidc.exchangeCode).not.toHaveBeenCalled();
    expect([...setCookies(response).keys()]).not.toContain("wms_session_0");
  });

  it("rejects a callback without a flow cookie (e.g. replayed or cross-browser)", async () => {
    const response = await callbackHandler(req("/bff/callback?code=abc&state=zzz"), deps());
    expect(response.headers.get("location")).toBe("http://localhost/login?error=flow_expired");
  });

  it("rejects an expired flow", async () => {
    const { cookie, state } = await startFlow();
    const later: Deps = { ...deps(), now: () => NOW + 601 };
    const response = await callbackHandler(req(`/bff/callback?code=abc&state=${state}`, { headers: { cookie } }), later);
    expect(response.headers.get("location")).toBe("http://localhost/login?error=flow_expired");
  });

  it("explains known failures and hides unknown ones", async () => {
    const { cookie, state } = await startFlow();
    vi.mocked(oidc.exchangeCode).mockResolvedValue({} as never);
    vi.mocked(oidc.sessionFromTokens).mockRejectedValue(new HttpError(403, "tenant_claim_missing"));
    let response = await callbackHandler(req(`/bff/callback?code=abc&state=${state}`, { headers: { cookie } }), deps());
    expect(response.headers.get("location")).toBe("http://localhost/login?error=tenant_claim_missing");

    vi.mocked(oidc.sessionFromTokens).mockRejectedValue(new HttpError(502, "some_internal_detail"));
    response = await callbackHandler(req(`/bff/callback?code=abc&state=${state}`, { headers: { cookie } }), deps());
    expect(response.headers.get("location")).toBe("http://localhost/login?error=login_failed");
  });
});

describe("logout", () => {
  const form = (headers: Record<string, string>) => req("/bff/logout", { method: "POST", headers });

  it("clears the session, ends the Keycloak session server-side and returns to sign-in without any token in the URL", async () => {
    const cookie = await sessionCookie();
    vi.mocked(oidc.endSession).mockResolvedValue(true);
    const response = await logoutHandler(form({ cookie, origin: "http://localhost" }), deps());
    expect(response.status).toBe(303);
    expect(response.headers.get("location")).toBe("http://localhost/login?signed_out=1");
    expect(oidc.endSession).toHaveBeenCalledWith(config, expect.anything(), "r1", undefined);
    expect(setCookies(response).get("wms_session_0")).toBe("");
  });

  it("still signs the user out locally when Keycloak cannot be reached", async () => {
    const cookie = await sessionCookie();
    vi.mocked(oidc.endSession).mockResolvedValue(false);
    const response = await logoutHandler(form({ cookie, origin: "http://localhost" }), deps());
    expect(response.headers.get("location")).toBe("http://localhost/login?signed_out=1");
    expect(setCookies(response).get("wms_session_0")).toBe("");
  });

  it("refuses a cross-site or origin-less post", async () => {
    const cookie = await sessionCookie();
    await expect(logoutHandler(form({ cookie, origin: "https://evil.example" }), deps())).rejects.toMatchObject({ status: 403 });
    await expect(logoutHandler(form({ cookie }), deps())).rejects.toMatchObject({ status: 403 });
  });

  it("is harmless when nobody is signed in", async () => {
    const response = await logoutHandler(form({ origin: "http://localhost" }), deps());
    expect(response.headers.get("location")).toBe("http://localhost/login?signed_out=1");
    expect(oidc.endSession).not.toHaveBeenCalled();
  });
});

describe("session endpoint", () => {
  it("returns the user without any token", async () => {
    const response = await sessionHandler(req("/bff/session", { headers: { cookie: await sessionCookie() } }), deps());
    expect(response.status).toBe(200);
    const text = await response.text();
    expect(text).not.toContain("access-1");
    expect(text).not.toContain("idt");
    expect(JSON.parse(text)).toMatchObject({ authenticated: true, user: { sub: "u1", tenantId: "t1" } });
    expect(response.headers.get("cache-control")).toBe("no-store");
  });

  it("answers 401 when signed out", async () => {
    const response = await sessionHandler(req("/bff/session"), deps());
    expect(response.status).toBe(401);
    expect(response.headers.get("content-type")).toBe("application/problem+json");
  });
});

describe("locale", () => {
  const post = (body: unknown, headers: Record<string, string> = {}) =>
    req("/bff/locale", { method: "POST", body: JSON.stringify(body), headers: { "x-wms-csrf": "1", "content-type": "application/json", ...headers } });

  it("stores a supported locale", async () => {
    const response = await localeHandler(post({ locale: "ar" }), deps());
    expect(response.status).toBe(204);
    expect(setCookies(response).get("wms_locale")).toBe("ar");
  });

  it("rejects unsupported values and missing CSRF header", async () => {
    expect((await localeHandler(post({ locale: "xx" }), deps())).status).toBe(400);
    await expect(localeHandler(post({ locale: "ar" }, { "x-wms-csrf": "0" }), deps())).rejects.toMatchObject({ status: 403 });
  });
});

describe("path safety", () => {
  it.each([
    [["items"], true],
    [["items", "123", "history"], true],
    [["a%20b"], true],
    [[], false],
    [[".."], false],
    [["%2e%2e"], false],
    [["a%2Fb"], false],
    [["a%5Cb"], false],
    [["a b"], false],
    [["%zz"], false],
    [["a\\b"], false],
  ])("%j -> %s", (segments, ok) => {
    expect(isSafePath(segments)).toBe(ok);
  });
});

describe("theme stylesheet", () => {
  const SAVED = "0b8f6c1e-5a43-4c8e-9a51-6d2f0e7b9c11";
  const library = {
    default_theme_id: "light",
    items: [
      { id: "light", name: "Light", preset: true, theme: FALLBACK_THEME },
      { id: SAVED, name: "Depot", preset: false, theme: { ...FALLBACK_THEME, color: { ...FALLBACK_THEME.color, primary: "#123456" } } },
    ],
  };
  const themes = () => vi.fn(async () => new Response(JSON.stringify(library), { status: 200, headers: { "content-type": "application/json" } }));

  beforeEach(() => {
    vi.mocked(bootstrap.loadBootstrap).mockResolvedValue({ data: bootstrap.DEGRADED_BOOTSTRAP, degraded: false });
  });

  it("serves the organisation default as CSS without asking the platform", async () => {
    const upstream = themes();
    const response = await themeCssHandler(req("/bff/theme.css"), deps(upstream as unknown as typeof fetch));
    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toBe("text/css; charset=utf-8");
    expect(response.headers.get("x-content-type-options")).toBe("nosniff");
    expect(await response.text()).toContain(`--color-primary:${FALLBACK_THEME.color.primary}`);
    expect(upstream).not.toHaveBeenCalled();
  });

  it("serves the user's chosen theme with their token, and answers 304 for the same CSS", async () => {
    const upstream = themes();
    const cookie = `${await sessionCookie()}; wms_theme=${SAVED}`;
    const response = await themeCssHandler(req("/bff/theme.css", { headers: { cookie } }), deps(upstream as unknown as typeof fetch));
    expect(await response.text()).toContain("--color-primary:#123456");
    const [url, init] = upstream.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://svc-platform:8000/api/platform/v1/themes");
    expect(new Headers(init.headers).get("authorization")).toBe("Bearer access-1");

    const etag = response.headers.get("etag")!;
    const again = await themeCssHandler(req("/bff/theme.css", { headers: { cookie, "if-none-match": etag } }), deps(themes() as unknown as typeof fetch));
    expect(again.status).toBe(304);
  });

  it("falls back to the default for an unknown theme, a malformed cookie or no session", async () => {
    const css = async (cookie: string) => (await themeCssHandler(req("/bff/theme.css", { headers: { cookie } }), deps(themes() as unknown as typeof fetch))).text();
    const fallback = `--color-primary:${FALLBACK_THEME.color.primary}`;
    expect(await css(`${await sessionCookie()}; wms_theme=7e1d6a52-8e7b-4f4e-8a0c-3f6f1b2c4d5e`)).toContain(fallback);
    expect(await css(`${await sessionCookie()}; wms_theme=..%2Fx`)).toContain(fallback);
    expect(await css(`wms_theme=${SAVED}`)).toContain(fallback);
  });
});

describe("api proxy", () => {
  const call = (path: string[], init: RequestInit & { headers?: Record<string, string> } = {}, d = deps()) =>
    proxyHandler(req(`/bff/api/x/${path.join("/")}?limit=5`, init), "inventory", path, d);

  it("forwards with the user's bearer token, never the cookie", async () => {
    const upstream = vi.fn(async () => new Response('{"ok":true}', { status: 200, headers: { "content-type": "application/json", "set-cookie": "evil=1", "x-internal": "secret" } }));
    const cookie = await sessionCookie();
    const response = await call(["stock", "levels"], { headers: { cookie, accept: "application/json" } }, deps(upstream as unknown as typeof fetch));

    expect(response.status).toBe(200);
    const [url, init] = upstream.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://svc-inventory:8000/api/inventory/stock/levels?limit=5");
    const sent = new Headers(init.headers);
    expect(sent.get("authorization")).toBe("Bearer access-1");
    expect(sent.get("cookie")).toBeNull();
    expect(response.headers.get("cache-control")).toBe("private, no-store");
    expect(response.headers.get("set-cookie")).toBeNull();
    expect(response.headers.get("x-internal")).toBeNull();
    expect(await response.json()).toEqual({ ok: true });
  });

  it("requires a session", async () => {
    const upstream = vi.fn();
    const response = await call(["stock"], {}, deps(upstream as unknown as typeof fetch));
    expect(response.status).toBe(401);
    expect(upstream).not.toHaveBeenCalled();
  });

  it("requires the CSRF header for writes, but not for reads", async () => {
    const upstream = vi.fn(async () => new Response(null, { status: 204 }));
    const cookie = await sessionCookie();
    const d = deps(upstream as unknown as typeof fetch);
    await expect(call(["items"], { method: "POST", body: "{}", headers: { cookie, origin: "http://localhost" } }, d)).rejects.toMatchObject({ status: 403 });
    const ok = await call(["items"], { method: "POST", body: "{}", headers: { cookie, origin: "http://localhost", "x-wms-csrf": "1" } }, d);
    expect(ok.status).toBe(204);
    expect(upstream).toHaveBeenCalledTimes(1);
  });

  it("rejects unknown services and traversal attempts", async () => {
    const cookie = await sessionCookie();
    const upstream = vi.fn();
    const d = deps(upstream as unknown as typeof fetch);
    expect((await proxyHandler(req("/x", { headers: { cookie } }), "keycloak", ["a"], d)).status).toBe(404);
    expect((await proxyHandler(req("/x", { headers: { cookie } }), "inventory", ["..", "admin"], d)).status).toBe(404);
    expect(upstream).not.toHaveBeenCalled();
  });

  it("maps upstream failures to 502/504 without leaking details", async () => {
    const cookie = await sessionCookie();
    const down = vi.fn(async () => {
      throw new Error("connect ECONNREFUSED 10.0.0.5:8000");
    });
    const response = await call(["a"], { headers: { cookie } }, deps(down as unknown as typeof fetch));
    expect(response.status).toBe(502);
    expect(JSON.stringify(await response.json())).not.toContain("10.0.0.5");

    const slow = vi.fn(async () => {
      throw Object.assign(new Error("timeout"), { name: "TimeoutError" });
    });
    expect((await call(["a"], { headers: { cookie } }, deps(slow as unknown as typeof fetch))).status).toBe(504);
  });

  it("passes the upstream status through (including problem documents)", async () => {
    const cookie = await sessionCookie();
    const upstream = vi.fn(async () => new Response('{"code":"X"}', { status: 409, headers: { "content-type": "application/problem+json" } }));
    const response = await call(["a"], { headers: { cookie } }, deps(upstream as unknown as typeof fetch));
    expect(response.status).toBe(409);
    expect(response.headers.get("content-type")).toBe("application/problem+json");
  });

  it("refreshes an expiring access token first and sends the new one", async () => {
    const stale = { ...session, accessExp: NOW + 5 };
    const fresh: Session = { ...session, accessToken: "access-2", accessExp: NOW + 600 };
    vi.mocked(oidc.refreshTokens).mockResolvedValue({ access_token: "access-2" } as never);
    vi.mocked(oidc.sessionFromTokens).mockResolvedValue(fresh);
    const upstream = vi.fn(async () => new Response("{}", { status: 200 }));
    const response = await call(["a"], { headers: { cookie: await sessionCookie(stale) } }, deps(upstream as unknown as typeof fetch));
    const sent = new Headers((upstream.mock.calls[0] as unknown as [string, RequestInit])[1].headers);
    expect(sent.get("authorization")).toBe("Bearer access-2");
    expect(setCookies(response).has("wms_session_0")).toBe(true);
  });

  it("forgets cached branding after a successful branding change only", async () => {
    const cookie = await sessionCookie();
    const write = { method: "PATCH", body: "{}", headers: { cookie, origin: "http://localhost", "x-wms-csrf": "1" } };
    const branding = (status: number, method = "PATCH") =>
      proxyHandler(
        req("/bff/api/platform/v1/branding", { ...write, method, body: method === "GET" ? undefined : "{}" }),
        "platform",
        ["v1", "branding"],
        deps(vi.fn(async () => new Response("{}", { status })) as unknown as typeof fetch),
      );
    const clear = vi.mocked(bootstrap.clearBootstrapCache);
    clear.mockClear();
    await branding(412);
    await branding(200, "GET");
    expect(clear).not.toHaveBeenCalled();
    await branding(200);
    expect(clear).toHaveBeenCalledTimes(1);
  });
});
