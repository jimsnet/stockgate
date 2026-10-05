import { createHash, randomBytes } from "node:crypto";
import { createRemoteJWKSet, jwtVerify, type JWTPayload } from "jose";
import type { WebConfig } from "./config";
import { LOGIN_PATH } from "./constants";
import { HttpError, type PublicOrigin } from "./origin";
import type { Session } from "./session";

/** Where the browser is sent after Keycloak, and the callback Keycloak sends it back to. */
export const CALLBACK_PATH = "/bff/callback";
export { LOGIN_PATH };
export const DEFAULT_LANDING = "/app/overview";

export interface Pkce {
  verifier: string;
  challenge: string;
}

export function pkcePair(): Pkce {
  const verifier = randomBytes(32).toString("base64url");
  return { verifier, challenge: challengeFor(verifier) };
}

export function challengeFor(verifier: string): string {
  return createHash("sha256").update(verifier).digest("base64url");
}

export function randomToken(bytes = 24): string {
  return randomBytes(bytes).toString("base64url");
}

/**
 * Only same-site, absolute-path targets survive. Anything that could leave the site
 * ("//evil", "/\evil", "https://evil", "javascript:") or loop through the BFF is replaced by the landing page.
 */
export function safeReturnTo(raw: string | null | undefined): string {
  if (!raw || raw.length > 512) return DEFAULT_LANDING;
  if (!raw.startsWith("/") || raw.startsWith("//") || raw.includes("\\")) return DEFAULT_LANDING;
  // control characters and encoded slashes/backslashes at the start are used to smuggle hosts
  if (/[\u0000-\u001f\u007f]/.test(raw) || /^\/(%2f|%5c)/i.test(raw)) return DEFAULT_LANDING;
  if (raw.startsWith("/bff/") || raw === LOGIN_PATH || raw.startsWith(`${LOGIN_PATH}?`)) return DEFAULT_LANDING;
  return raw;
}

/** URL a browser uses (public host). */
export function publicRealmUrl(config: WebConfig, origin: PublicOrigin): string {
  return `${origin.origin}${config.keycloakPublicPath}/realms/${config.realm}`;
}

function internalRealmUrl(config: WebConfig): string {
  return `${config.keycloakInternalUrl}/realms/${config.realm}`;
}

export function buildAuthorizeUrl(
  config: WebConfig,
  origin: PublicOrigin,
  params: { state: string; nonce: string; challenge: string; locale?: string },
): string {
  const url = new URL(`${publicRealmUrl(config, origin)}/protocol/openid-connect/auth`);
  url.searchParams.set("client_id", config.clientId);
  url.searchParams.set("response_type", "code");
  url.searchParams.set("scope", "openid profile email");
  url.searchParams.set("redirect_uri", `${origin.origin}${CALLBACK_PATH}`);
  url.searchParams.set("state", params.state);
  url.searchParams.set("nonce", params.nonce);
  url.searchParams.set("code_challenge", params.challenge);
  url.searchParams.set("code_challenge_method", "S256");
  if (params.locale) url.searchParams.set("ui_locales", params.locale);
  return url.toString();
}

/**
 * Ends the Keycloak session from the server (RFC-style back-channel logout with the refresh token), so no token
 * ever appears in a browser URL, access log or Referer header. Best effort: the local session is cleared either way,
 * and a failure only means the identity provider session lives until it times out.
 */
export async function endSession(
  config: WebConfig,
  origin: PublicOrigin,
  refreshToken: string,
  fetchImpl: typeof fetch = fetch,
): Promise<boolean> {
  try {
    const response = await fetchImpl(`${internalRealmUrl(config)}/protocol/openid-connect/logout`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        "x-forwarded-host": origin.host,
        "x-forwarded-proto": origin.protocol,
      },
      body: new URLSearchParams({
        client_id: config.clientId,
        client_secret: config.clientSecret,
        refresh_token: refreshToken,
      }),
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    return response.ok;
  } catch {
    return false;
  }
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  id_token: string;
  expires_in: number;
  refresh_expires_in?: number;
}

type Fetch = typeof fetch;

async function tokenRequest(
  config: WebConfig,
  origin: PublicOrigin,
  form: Record<string, string>,
  fetchImpl: Fetch,
): Promise<TokenResponse> {
  const body = new URLSearchParams({ client_id: config.clientId, client_secret: config.clientSecret, ...form });
  const response = await fetchImpl(`${internalRealmUrl(config)}/protocol/openid-connect/token`, {
    method: "POST",
    headers: {
      "content-type": "application/x-www-form-urlencoded",
      // Keycloak derives the token issuer from the host the *browser* used, so tell it which that was.
      "x-forwarded-host": origin.host,
      "x-forwarded-proto": origin.protocol,
    },
    body,
    cache: "no-store",
  });
  if (!response.ok) {
    const detail = (await response.json().catch(() => ({}))) as { error?: string };
    throw new HttpError(response.status === 400 ? 401 : 502, detail.error ?? "token_endpoint_failed");
  }
  return (await response.json()) as TokenResponse;
}

export function exchangeCode(
  config: WebConfig,
  origin: PublicOrigin,
  code: string,
  verifier: string,
  fetchImpl: Fetch = fetch,
): Promise<TokenResponse> {
  return tokenRequest(
    config,
    origin,
    {
      grant_type: "authorization_code",
      code,
      code_verifier: verifier,
      redirect_uri: `${origin.origin}${CALLBACK_PATH}`,
    },
    fetchImpl,
  );
}

export function refreshTokens(
  config: WebConfig,
  origin: PublicOrigin,
  refreshToken: string,
  fetchImpl: Fetch = fetch,
): Promise<TokenResponse> {
  return tokenRequest(config, origin, { grant_type: "refresh_token", refresh_token: refreshToken }, fetchImpl);
}

type KeySet = ReturnType<typeof createRemoteJWKSet>;
const keySets = new Map<string, KeySet>();

function keySetFor(config: WebConfig): KeySet {
  const url = `${internalRealmUrl(config)}/protocol/openid-connect/certs`;
  let set = keySets.get(url);
  if (!set) {
    set = createRemoteJWKSet(new URL(url), { cooldownDuration: 30_000, cacheMaxAge: 600_000 });
    keySets.set(url, set);
  }
  return set;
}

function asStrings(value: unknown): string[] {
  if (Array.isArray(value)) return value.filter((v): v is string => typeof v === "string");
  return typeof value === "string" ? [value] : [];
}

function str(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

function joinName(claims: JWTPayload): string | null {
  const direct = str(claims.name);
  if (direct) return direct;
  const parts = [str(claims.given_name), str(claims.family_name)].filter(Boolean);
  return parts.length ? parts.join(" ") : null;
}

export interface VerifyOptions {
  nonce?: string;
  now?: number;
  /** test seam: skip the network key fetch */
  keys?: Parameters<typeof jwtVerify>[1];
}

/**
 * Verifies the id token (signature, issuer = the host the user came in on, audience = this client, nonce)
 * and the access token (signature, issuer, audience `wms-api`, tenant claim), then builds the session.
 */
export async function sessionFromTokens(
  config: WebConfig,
  origin: PublicOrigin,
  tokens: TokenResponse,
  options: VerifyOptions = {},
): Promise<Session> {
  const issuer = publicRealmUrl(config, origin);
  const keys = options.keys ?? keySetFor(config);
  const verify = (token: string, audience: string) =>
    jwtVerify(token, keys as never, { issuer, audience, algorithms: ["RS256", "ES256", "PS256"] });

  let idClaims: JWTPayload;
  let accessClaims: JWTPayload;
  try {
    idClaims = (await verify(tokens.id_token, config.clientId)).payload;
    accessClaims = (await verify(tokens.access_token, "wms-api")).payload;
  } catch {
    throw new HttpError(401, "token_invalid");
  }
  if (options.nonce !== undefined && idClaims.nonce !== options.nonce) throw new HttpError(401, "nonce_mismatch");
  if (idClaims.sub !== accessClaims.sub || !idClaims.sub) throw new HttpError(401, "subject_mismatch");

  const tenantId = str(accessClaims.tenant_id);
  if (!tenantId) throw new HttpError(403, "tenant_claim_missing");

  const now = options.now ?? Math.floor(Date.now() / 1000);
  const refreshLifetime = tokens.refresh_expires_in ?? 1800;
  return {
    v: 1,
    sub: idClaims.sub,
    username: str(accessClaims.preferred_username) ?? str(idClaims.preferred_username),
    name: joinName(idClaims) ?? joinName(accessClaims),
    email: str(idClaims.email) ?? str(accessClaims.email),
    tenantId,
    roles: asStrings(accessClaims.roles),
    scopes: asStrings(accessClaims.facility_scopes),
    accessToken: tokens.access_token,
    accessExp: typeof accessClaims.exp === "number" ? accessClaims.exp : now + tokens.expires_in,
    refreshToken: tokens.refresh_token,
    refreshExp: now + refreshLifetime,
    idToken: tokens.id_token,
    issuedAt: now,
  };
}
