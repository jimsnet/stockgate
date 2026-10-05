import { NextResponse, type NextRequest } from "next/server";
import { NONCE_HEADER, PATH_HEADER } from "@/lib/constants";

/**
 * Sets a Content-Security-Policy with a per-request nonce (no inline scripts, no third-party origins) and tells
 * server components which path was requested, so a signed-out visitor can be sent to sign-in and then back.
 *
 * Authentication itself is not decided here: every page and the API proxy validate the session, so nothing
 * depends on this file for access control.
 */
export function middleware(request: NextRequest) {
  const nonce = btoa(crypto.randomUUID());
  const dev = process.env.NODE_ENV !== "production";
  const csp = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ""}`,
    // Theme variables are emitted in a <style> element; React also sets style attributes.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self'",
    "connect-src 'self'",
    "media-src 'self' blob:",
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");

  const requestHeaders = new Headers(request.headers);
  requestHeaders.set(NONCE_HEADER, nonce);
  requestHeaders.set(PATH_HEADER, `${request.nextUrl.pathname}${request.nextUrl.search}`);
  requestHeaders.set("content-security-policy", csp);

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("content-security-policy", csp);
  return response;
}

export const config = {
  matcher: [{ source: "/((?!bff/|_next/static|_next/image|favicon.ico).*)" }],
};
