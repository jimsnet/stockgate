/**
 * Browser-side calls to the services, always through the BFF (`/bff/api/<service>/...`), which adds the
 * user's token. Errors arrive as problem+json; the UI translates the stable `code`, never the text.
 */

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly extras: Record<string, unknown> = {},
  ) {
    super(code);
    this.name = "ApiError";
  }
}

export interface Paged<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

interface CallOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  /** sent as JSON */
  body?: unknown;
  /** sent as-is with its own content type (file uploads) */
  file?: Blob;
  /** record version the user edited; the service refuses the change if someone else saved first */
  version?: number;
  /** an array value is sent as a repeated parameter */
  query?: Record<string, string | number | boolean | readonly string[] | null | undefined>;
  /** extra request headers (e.g. idempotency-key); cannot replace the ones set here */
  headers?: Record<string, string>;
  signal?: AbortSignal;
}

export function apiUrl(path: string, query?: CallOptions["query"]): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (Array.isArray(value)) for (const item of value) params.append(key, item);
    else if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const search = params.toString();
  return `/bff/api/${path.replace(/^\/+/, "")}${search ? `?${search}` : ""}`;
}

export async function api<T>(path: string, options: CallOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { ...options.headers, accept: "application/json" };
  if (method !== "GET") headers["x-wms-csrf"] = "1";
  if (options.file !== undefined) headers["content-type"] = options.file.type || "application/octet-stream";
  else if (options.body !== undefined) headers["content-type"] = "application/json";
  if (options.version !== undefined) headers["if-match"] = `"${options.version}"`;

  let response: Response;
  try {
    response = await fetch(apiUrl(path, options.query), {
      method,
      headers,
      body: options.file ?? (options.body === undefined ? undefined : JSON.stringify(options.body)),
      cache: "no-store",
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "NETWORK_ERROR");
  }
  if (response.ok) return (response.status === 204 ? undefined : await response.json()) as T;

  let code = "INTERNAL_ERROR";
  let extras: Record<string, unknown> = {};
  try {
    const problem = (await response.json()) as { code?: unknown; extras?: unknown };
    if (typeof problem.code === "string") code = problem.code.toUpperCase();
    if (problem.extras && typeof problem.extras === "object") extras = problem.extras as Record<string, unknown>;
  } catch {
    // not problem+json (e.g. a proxy error page): keep the generic code
  }
  throw new ApiError(response.status, code, extras);
}
