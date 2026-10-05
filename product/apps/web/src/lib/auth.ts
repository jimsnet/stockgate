import type { WebConfig } from "./config";
import { refreshTokens, sessionFromTokens, type TokenResponse } from "./oidc";
import { HttpError, type PublicOrigin } from "./origin";
import {
  SESSION_COOKIE,
  joinChunks,
  openSession,
  sealSession,
  sessionCookieWrites,
  type Session,
} from "./session";

/** The subset of Next's cookie store this module needs (also easy to fake in tests). */
export interface CookieStore {
  getAll(): { name: string; value: string }[];
  get(name: string): { value: string } | undefined;
  set(name: string, value: string, options: CookieOptions): unknown;
}

export interface CookieOptions {
  httpOnly: boolean;
  secure: boolean;
  sameSite: "lax" | "strict";
  path: string;
  maxAge: number;
}

const REFRESH_SKEW_SECONDS = 30;

export function cookieOptions(secure: boolean, maxAge: number, path = "/"): CookieOptions {
  return { httpOnly: true, secure, sameSite: "lax", path, maxAge };
}

export async function readSession(
  store: CookieStore,
  config: Pick<WebConfig, "sessionKey">,
  nowSeconds = Math.floor(Date.now() / 1000),
): Promise<Session | null> {
  const token = joinChunks((name) => store.get(name)?.value);
  if (!token) return null;
  return openSession(token, config.sessionKey, nowSeconds);
}

export async function writeSession(
  store: CookieStore,
  config: Pick<WebConfig, "sessionKey">,
  session: Session,
  secure: boolean,
  nowSeconds = Math.floor(Date.now() / 1000),
): Promise<void> {
  const sealed = await sealSession(session, config.sessionKey);
  const maxAge = Math.max(1, session.refreshExp - nowSeconds);
  const existing = store
    .getAll()
    .map((c) => c.name)
    .filter((n) => n.startsWith(`${SESSION_COOKIE}_`));
  for (const write of sessionCookieWrites(sealed, maxAge, existing)) {
    store.set(write.name, write.value, cookieOptions(secure, write.maxAge));
  }
}

export function clearSession(store: CookieStore, secure: boolean): void {
  for (const { name } of store.getAll()) {
    if (name.startsWith(`${SESSION_COOKIE}_`)) store.set(name, "", cookieOptions(secure, 0));
  }
}

const inflight = new Map<string, Promise<TokenResponse>>();

/** Concurrent requests carrying the same refresh token share one call to Keycloak. */
function refreshOnce(config: WebConfig, origin: PublicOrigin, refreshToken: string): Promise<TokenResponse> {
  let pending = inflight.get(refreshToken);
  if (!pending) {
    pending = refreshTokens(config, origin, refreshToken).then(
      (tokens) => {
        // keep the result briefly so a request that raced us with the old cookie reuses it
        setTimeout(() => inflight.delete(refreshToken), 5_000).unref?.();
        return tokens;
      },
      (error: unknown) => {
        inflight.delete(refreshToken); // failures are never cached: the next request tries again
        throw error;
      },
    );
    inflight.set(refreshToken, pending);
  }
  return pending;
}

export interface Fresh {
  session: Session;
  refreshed: boolean;
}

/**
 * Returns a session whose access token is valid for at least a short while, refreshing it first if needed.
 * A refresh Keycloak refuses ends the session (cookies cleared, 401 `session_expired`).
 */
export async function ensureFresh(
  store: CookieStore,
  config: WebConfig,
  origin: PublicOrigin,
  session: Session,
  nowSeconds = Math.floor(Date.now() / 1000),
): Promise<Fresh> {
  if (session.accessExp - nowSeconds > REFRESH_SKEW_SECONDS) return { session, refreshed: false };
  let tokens: TokenResponse;
  try {
    tokens = await refreshOnce(config, origin, session.refreshToken);
  } catch (error) {
    if (error instanceof HttpError && error.status === 401) {
      clearSession(store, origin.secure);
      throw new HttpError(401, "session_expired");
    }
    throw error;
  }
  let next: Session;
  try {
    next = await sessionFromTokens(config, origin, tokens, { now: nowSeconds });
  } catch (error) {
    clearSession(store, origin.secure);
    throw error instanceof HttpError ? error : new HttpError(401, "session_expired");
  }
  if (next.sub !== session.sub) {
    clearSession(store, origin.secure);
    throw new HttpError(401, "session_expired");
  }
  await writeSession(store, config, next, origin.secure, nowSeconds);
  return { session: next, refreshed: true };
}
