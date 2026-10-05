import { HttpError } from "./origin";

export const CSRF_HEADER = "x-wms-csrf";
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

interface RequestLike {
  method: string;
  headers: { get(name: string): string | null };
}

/**
 * CSRF defence for cookie-authenticated requests, layered on SameSite=Lax cookies:
 *  1. Fetch metadata: a request the browser says is cross-site is refused.
 *  2. If an Origin header is present it must equal our public origin.
 *  3. State-changing API calls must carry a custom header that cross-site forms cannot set
 *     (and that cross-origin fetches could only add after a CORS preflight, which we never allow).
 *
 * `requireHeader: false` is for plain HTML form posts (sign out), which require a matching Origin instead.
 */
export function assertCsrfSafe(
  request: RequestLike,
  publicOrigin: string,
  options: { requireHeader: boolean } = { requireHeader: true },
): void {
  if (SAFE_METHODS.has(request.method.toUpperCase())) return;

  const site = request.headers.get("sec-fetch-site");
  if (site && site !== "same-origin" && site !== "none") throw new HttpError(403, "csrf_cross_site");

  const origin = request.headers.get("origin");
  if (origin !== null && origin !== publicOrigin) throw new HttpError(403, "csrf_origin_mismatch");

  if (options.requireHeader) {
    if (request.headers.get(CSRF_HEADER) !== "1") throw new HttpError(403, "csrf_header_missing");
  } else if (origin === null) {
    throw new HttpError(403, "csrf_origin_missing");
  }
}
