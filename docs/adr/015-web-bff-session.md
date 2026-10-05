# ADR-015: Web app as a backend-for-frontend (BFF) with server-side tokens

## Status

Accepted — 2026-10-06 (Phase 1, tasks P1-W01–W07)

## Context

The browser app must sign users in through Keycloak (ADR-002, ADR-014) and call the Python services (ADR-003) on behalf of the signed-in user. The usual alternative, a single-page app that holds access and refresh tokens in JavaScript, exposes long-lived credentials to any script that runs on the page (XSS, a compromised dependency, a browser extension). The product is white-label and multi-tenant, so a stolen token is a cross-customer incident, not only a single-user problem.

## Decision

**The browser never sees an OAuth token.** The Next.js app is a BFF:

1. **Sign-in** is the OIDC authorization-code flow with PKCE (S256), `state` and `nonce`, run by the web server (confidential client `wms-web`). The client secret and the session key are read from OpenBao with the web app's own AppRole (`secret/wms/<env>/oidc/web`, `.../app`), never from the image or the browser.
2. **Session** is an encrypted cookie (JWE `dir`/A256GCM, key derived with HKDF from the OpenBao session secret), `HttpOnly`, `SameSite=Lax`, `Secure` on HTTPS, split into at most six chunks. It holds the user's identity, the access/refresh/ID tokens and their expiry. There is no server-side session store in R1 (one less stateful component); revocation relies on short access-token life (10 min) and Keycloak session limits.
3. **API calls** go to `/bff/api/<service>/<path>`. The BFF validates the service name against an allow-list and the path against traversal, refreshes the access token when it is within 30 s of expiry (concurrent refreshes are de-duplicated), attaches `Authorization: Bearer`, and forwards. Responses are `Cache-Control: private, no-store`; `Set-Cookie` and internal headers are not passed through. The services still validate every token themselves (ADR-002); the BFF is not a trust boundary for authorization.
4. **CSRF**: `SameSite=Lax` plus Fetch-Metadata (`Sec-Fetch-Site`), an `Origin` check, and a required `x-wms-csrf: 1` header on state-changing calls. Sign-out is a plain form `POST` and requires a matching `Origin`.
5. **Sign-out** ends the Keycloak session from the server (back-channel `logout` with the refresh token) and clears the cookies. No token is ever placed in a URL, so tokens cannot reach access logs, `Referer` headers or browser history.
6. **Public origin**: the issuer in tokens and the redirect URI follow the host the user typed (`localhost`, `stockgate.flagestrator.com`, …). The web app takes it from the gateway's `X-Forwarded-*` headers and accepts it only if the hostname is in `PUBLIC_HOSTS`. The server-to-Keycloak calls travel over the internal network but carry the same forwarded host, so the `iss` claim matches what the browser used.
7. **Content-Security-Policy** with a per-request nonce (`script-src 'self' 'nonce-…' 'strict-dynamic'`, no third-party origins). Authorization is decided by pages and the proxy, not by the middleware.

**Branding and language** are resolved on the server per request: bootstrap data (public, per host) is fetched from the platform service and cached for 30 s with a stale fallback; theme tokens are validated again in the web app and written as CSS variables; the language comes from a cookie, then the tenant default. If branding cannot be loaded, the UI shows neutral defaults and an administrator warning; it never invents a brand name.

## Consequences

- No client-side token handling code exists, which removes a whole class of defects, but every API call has one extra hop.
- The cookie is large (about 3 KB per chunk). The cap on chunks means a user with an unusually large number of facility scopes could exceed it; sign-in fails with a clear error rather than truncating. If this occurs, move scopes out of the token (fetch them from the platform service) or add a server-side store (Redis is already optional, ADR-011).
- Uploads through the proxy are capped at about 12 MB; large files (logo, label PDFs) will use pre-signed URLs from the service instead.
- Logging out one device does not invalidate copies of a cookie held elsewhere until the access token expires (≤10 min) or Keycloak refuses the refresh. A server-side store would shorten this; deferred.
- Production needs `Secure` cookies, which means HTTPS at the gateway (P1-I04).
