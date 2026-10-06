import { createHash, timingSafeEqual } from "node:crypto";
import { NextResponse } from "next/server";
import { cookieOptions, clearSession, ensureFresh, readSession, writeSession } from "./auth";
import { clearBootstrapCache, loadBootstrap } from "./bootstrap";
import { THEME_COOKIE, THEME_ID } from "./constants";
import type { WebConfig } from "./config";
import { SERVICES } from "./config";
import { assertCsrfSafe } from "./csrf";
import { CookieJar } from "./jar";
import { LOCALE_COOKIE, isLocale } from "./locales";
import { log } from "./log";
import {
  buildAuthorizeUrl,
  endSession,
  exchangeCode,
  pkcePair,
  randomToken,
  safeReturnTo,
  sessionFromTokens,
} from "./oidc";
import { HttpError, resolvePublicOrigin, type PublicOrigin } from "./origin";
import { errorResponse, problem } from "./problem";
import { openJson, sealJson, toUser } from "./session";
import { parseTheme, themeToCss, type Theme } from "./theme";

export interface Deps {
  config: WebConfig;
  fetchImpl?: typeof fetch;
  /** epoch seconds */
  now?: () => number;
}

export const FLOW_COOKIE = "wms_flow";
const FLOW_PATH = "/bff";
const FLOW_TTL_SECONDS = 600;
const MAX_BODY_BYTES = 12 * 1024 * 1024;
const UPSTREAM_TIMEOUT_MS = 30_000;

/** Error codes the login page knows how to explain; anything else is shown as a generic failure. */
export const LOGIN_ERROR_CODES = [
  "access_denied",
  "flow_expired",
  "state_mismatch",
  "invalid_callback",
  "token_invalid",
  "nonce_mismatch",
  "subject_mismatch",
  "tenant_claim_missing",
  "invalid_grant",
  "session_expired",
  "login_failed",
] as const;

interface Flow {
  state: string;
  nonce: string;
  verifier: string;
  returnTo: string;
  exp: number;
}

const nowOf = (deps: Deps) => (deps.now ?? (() => Math.floor(Date.now() / 1000)))();

function redirect(origin: PublicOrigin, path: string, status: 302 | 303 = 302): NextResponse {
  const response = NextResponse.redirect(new URL(path, origin.origin), status);
  response.headers.set("cache-control", "no-store");
  return response;
}

function loginWithError(code: string): string {
  const known = (LOGIN_ERROR_CODES as readonly string[]).includes(code) ? code : "login_failed";
  return `/login?error=${known}`;
}

function sameSecret(a: string, b: string): boolean {
  const x = Buffer.from(a);
  const y = Buffer.from(b);
  return x.length === y.length && timingSafeEqual(x, y);
}

// ---------------------------------------------------------------- login

export async function loginHandler(request: Request, deps: Deps): Promise<NextResponse> {
  const { config } = deps;
  const origin = resolvePublicOrigin(request.headers, config.publicHosts);
  const jar = new CookieJar(request.headers.get("cookie"));
  const params = new URL(request.url).searchParams;
  const returnTo = safeReturnTo(params.get("return_to"));

  if (await readSession(jar, config, nowOf(deps))) return redirect(origin, returnTo);

  const pkce = pkcePair();
  const flow: Flow = {
    state: randomToken(),
    nonce: randomToken(),
    verifier: pkce.verifier,
    returnTo,
    exp: nowOf(deps) + FLOW_TTL_SECONDS,
  };
  jar.set(FLOW_COOKIE, await sealJson(flow, config.sessionKey), cookieOptions(origin.secure, FLOW_TTL_SECONDS, FLOW_PATH));

  const locale = jar.get(LOCALE_COOKIE)?.value;
  const url = buildAuthorizeUrl(config, origin, {
    state: flow.state,
    nonce: flow.nonce,
    challenge: pkce.challenge,
    locale: isLocale(locale) ? locale : undefined,
  });
  const response = NextResponse.redirect(url, 302);
  response.headers.set("cache-control", "no-store");
  return jar.applyTo(response);
}

// ------------------------------------------------------------- callback

export async function callbackHandler(request: Request, deps: Deps): Promise<NextResponse> {
  const { config } = deps;
  const origin = resolvePublicOrigin(request.headers, config.publicHosts);
  const jar = new CookieJar(request.headers.get("cookie"));
  const params = new URL(request.url).searchParams;

  const raw = jar.get(FLOW_COOKIE)?.value;
  const flow = raw ? await openJson<Flow>(raw, config.sessionKey) : null;
  // a flow is single-use whatever happens next
  jar.set(FLOW_COOKIE, "", cookieOptions(origin.secure, 0, FLOW_PATH));

  const fail = (code: string) => jar.applyTo(redirect(origin, loginWithError(code)));

  if (!flow || flow.exp < nowOf(deps)) return fail("flow_expired");
  if (params.get("error")) {
    log("info", "login refused by identity provider", { reason: params.get("error") });
    return fail("access_denied");
  }
  const state = params.get("state");
  const code = params.get("code");
  if (!state || !sameSecret(state, flow.state)) return fail("state_mismatch");
  if (!code) return fail("invalid_callback");

  try {
    const tokens = await exchangeCode(config, origin, code, flow.verifier, deps.fetchImpl);
    const session = await sessionFromTokens(config, origin, tokens, { nonce: flow.nonce, now: nowOf(deps) });
    await writeSession(jar, config, session, origin.secure, nowOf(deps));
    log("info", "user signed in", { sub: session.sub, tenant_id: session.tenantId });
    return jar.applyTo(redirect(origin, safeReturnTo(flow.returnTo)));
  } catch (error) {
    const reason = error instanceof HttpError ? error.code : "login_failed";
    log("warn", "sign-in failed", { reason });
    return fail(reason);
  }
}

// --------------------------------------------------------------- logout

/** POST only (an <img> or link must not be able to sign a user out). Plain HTML form, so the Origin header is the CSRF check. */
export async function logoutHandler(request: Request, deps: Deps): Promise<NextResponse> {
  const { config } = deps;
  const origin = resolvePublicOrigin(request.headers, config.publicHosts);
  assertCsrfSafe(request, origin.origin, { requireHeader: false });

  const jar = new CookieJar(request.headers.get("cookie"));
  const session = await readSession(jar, config, nowOf(deps));
  clearSession(jar, origin.secure);
  if (session) {
    const ended = await endSession(config, origin, session.refreshToken, deps.fetchImpl);
    log(ended ? "info" : "warn", ended ? "user signed out" : "user signed out locally; identity provider session not ended", {
      sub: session.sub,
    });
  }
  const response = NextResponse.redirect(new URL("/login?signed_out=1", origin.origin), 303);
  response.headers.set("cache-control", "no-store");
  return jar.applyTo(response);
}

// -------------------------------------------------------------- session

export async function sessionHandler(request: Request, deps: Deps): Promise<NextResponse> {
  const { config } = deps;
  const origin = resolvePublicOrigin(request.headers, config.publicHosts);
  const jar = new CookieJar(request.headers.get("cookie"));
  const existing = await readSession(jar, config, nowOf(deps));
  if (!existing) return problem(401, "unauthenticated");
  try {
    const { session } = await ensureFresh(jar, config, origin, existing, nowOf(deps));
    return jar.applyTo(
      NextResponse.json(
        { authenticated: true, user: toUser(session), expires_at: session.refreshExp },
        { headers: { "cache-control": "no-store" } },
      ),
    );
  } catch (error) {
    return jar.applyTo(errorResponse(error));
  }
}

// --------------------------------------------------------------- locale

export async function localeHandler(request: Request, deps: Deps): Promise<NextResponse> {
  const { config } = deps;
  const origin = resolvePublicOrigin(request.headers, config.publicHosts);
  assertCsrfSafe(request, origin.origin);
  const body = (await request.json().catch(() => null)) as { locale?: unknown } | null;
  if (!body || !isLocale(body.locale)) return problem(400, "invalid_locale");
  const jar = new CookieJar(null);
  jar.set(LOCALE_COOKIE, body.locale, cookieOptions(origin.secure, 60 * 60 * 24 * 365));
  return jar.applyTo(new NextResponse(null, { status: 204 }));
}

// ----------------------------------------------------------- theme.css

/**
 * The page's theme as a stylesheet of its own (no inline CSS): the theme the user picked, if they are
 * signed in and it still exists, else the organisation's default from bootstrap. Tokens are validated
 * again here (parseTheme) before they become CSS. Browsers revalidate on every full page load (ETag).
 */
export async function themeCssHandler(request: Request, deps: Deps): Promise<NextResponse> {
  const { config } = deps;
  const origin = resolvePublicOrigin(request.headers, config.publicHosts);
  const jar = new CookieJar(request.headers.get("cookie"));
  const { data } = await loadBootstrap(config, origin, deps.fetchImpl);
  let theme = data.branding.theme;

  const chosen = jar.get(THEME_COOKIE)?.value;
  if (chosen && THEME_ID.test(chosen) && chosen !== data.branding.defaultThemeId) {
    const picked = await chosenTheme(jar, chosen, origin, deps);
    if (picked) theme = picked;
  }

  const css = themeToCss(theme);
  const etag = `"${createHash("sha256").update(css).digest("base64url").slice(0, 22)}"`;
  const headers = {
    "content-type": "text/css; charset=utf-8",
    "cache-control": "private, no-cache",
    etag,
    vary: "Cookie",
    "x-content-type-options": "nosniff",
  };
  if (request.headers.get("if-none-match") === etag) return jar.applyTo(new NextResponse(null, { status: 304, headers }));
  return jar.applyTo(new NextResponse(css, { status: 200, headers }));
}

async function chosenTheme(jar: CookieJar, id: string, origin: PublicOrigin, deps: Deps): Promise<Theme | null> {
  const existing = await readSession(jar, deps.config, nowOf(deps));
  if (!existing) return null;
  try {
    const { session } = await ensureFresh(jar, deps.config, origin, existing, nowOf(deps));
    const response = await (deps.fetchImpl ?? fetch)(`${deps.config.serviceBaseUrl("platform")}/api/platform/v1/themes`, {
      headers: { authorization: `Bearer ${session.accessToken}`, accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
    if (!response.ok) return null;
    const list = (await response.json()) as { items?: { id?: unknown; theme?: unknown }[] };
    const item = list.items?.find((t) => t.id === id);
    return item ? parseTheme(item.theme) : null;
  } catch {
    return null; // the default theme is always a safe answer
  }
}

// ---------------------------------------------------------------- proxy

const SEGMENT = /^[A-Za-z0-9._~!$&'()*+,;=:@%-]+$/;
const FORWARD_REQUEST_HEADERS = [
  "accept",
  "accept-language",
  "content-type",
  "if-none-match",
  "if-match",
  "idempotency-key",
  "x-request-id",
  "traceparent",
  "tracestate",
] as const;
const FORWARD_RESPONSE_HEADERS = [
  "content-type",
  "content-disposition",
  "content-language",
  "etag",
  "idempotent-replayed",
  "retry-after",
  "x-request-id",
] as const;

export function isSafePath(segments: readonly string[]): boolean {
  if (segments.length === 0) return false;
  return segments.every((s) => {
    if (!SEGMENT.test(s)) return false;
    let decoded: string;
    try {
      decoded = decodeURIComponent(s);
    } catch {
      return false;
    }
    return decoded !== "." && decoded !== ".." && !decoded.includes("/") && !decoded.includes("\\");
  });
}

export async function proxyHandler(
  request: Request,
  service: string,
  path: readonly string[],
  deps: Deps,
): Promise<NextResponse> {
  const { config } = deps;
  const origin = resolvePublicOrigin(request.headers, config.publicHosts);
  if (!(SERVICES as readonly string[]).includes(service) || !isSafePath(path)) return problem(404, "not_found");
  assertCsrfSafe(request, origin.origin);

  const jar = new CookieJar(request.headers.get("cookie"));
  const existing = await readSession(jar, config, nowOf(deps));
  if (!existing) return problem(401, "unauthenticated");

  let session;
  try {
    session = (await ensureFresh(jar, config, origin, existing, nowOf(deps))).session;
  } catch (error) {
    return jar.applyTo(errorResponse(error));
  }

  const declared = Number(request.headers.get("content-length") ?? "0");
  if (declared > MAX_BODY_BYTES) return jar.applyTo(problem(413, "payload_too_large"));
  const hasBody = !["GET", "HEAD"].includes(request.method);
  const body = hasBody ? await request.arrayBuffer() : undefined;
  if (body && body.byteLength > MAX_BODY_BYTES) return jar.applyTo(problem(413, "payload_too_large"));

  const headers = new Headers();
  for (const name of FORWARD_REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  headers.set("authorization", `Bearer ${session.accessToken}`);
  if (!headers.has("x-request-id")) headers.set("x-request-id", randomToken(12).replace(/[^A-Za-z0-9]/g, "x"));

  const search = new URL(request.url).search;
  const url = `${config.serviceBaseUrl(service)}/api/${service}/${path.join("/")}${search}`;

  let upstream: Response;
  try {
    upstream = await (deps.fetchImpl ?? fetch)(url, {
      method: request.method,
      headers,
      body,
      redirect: "manual",
      cache: "no-store",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
  } catch (error) {
    const timedOut = error instanceof Error && (error.name === "TimeoutError" || error.name === "AbortError");
    log("warn", "upstream call failed", { service, timed_out: timedOut });
    return jar.applyTo(problem(timedOut ? 504 : 502, timedOut ? "upstream_timeout" : "upstream_unavailable"));
  }
  // the admin sees the new branding on the next page load (other web replicas catch up within the cache TTL)
  const brandingWrite = service === "platform" && (path[1] === "branding" || path[1] === "themes");
  if ((hasBody || request.method === "DELETE") && upstream.ok && brandingWrite) clearBootstrapCache();

  const out = new Headers();
  for (const name of FORWARD_RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) out.set(name, value);
  }
  // personal data: browsers and shared caches must not keep it
  out.set("cache-control", "private, no-store");
  out.set("vary", "Cookie");
  const noBody = upstream.status === 204 || upstream.status === 304 || request.method === "HEAD";
  return jar.applyTo(
    new NextResponse(noBody ? null : upstream.body, { status: upstream.status, headers: out }),
  );
}
