import { NextResponse } from "next/server";
import { log } from "./log";
import { HttpError } from "./origin";

const TITLES: Record<number, string> = {
  400: "Bad request",
  401: "Authentication required",
  403: "Forbidden",
  404: "Not found",
  413: "Payload too large",
  429: "Too many requests",
  502: "Bad gateway",
  503: "Service unavailable",
  504: "Gateway timeout",
};

/** RFC 9457 problem details, the same shape the services return, so the UI handles one error format. */
export function problem(status: number, code: string, detail?: string): NextResponse {
  return NextResponse.json(
    {
      type: `urn:wms:error:${code.toLowerCase().replace(/_/g, "-")}`,
      title: TITLES[status] ?? "Error",
      status,
      code: code.toUpperCase(),
      ...(detail ? { detail } : {}),
    },
    { status, headers: { "content-type": "application/problem+json", "cache-control": "no-store" } },
  );
}

/** Maps any failure to a response; unexpected errors are logged and never described to the client. */
export function errorResponse(error: unknown): NextResponse {
  if (error instanceof HttpError) return problem(error.status, error.code);
  log("error", "unhandled error in BFF", { error: error instanceof Error ? error.message : String(error) });
  return problem(500, "internal_error");
}
