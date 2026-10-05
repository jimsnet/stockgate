/**
 * The public origin the browser used, e.g. http://localhost or https://stockgate.flagestrator.com.
 *
 * Keycloak's token `iss`, the OIDC redirect URI and the cookie `Secure` flag all depend on it, so it is
 * taken from the gateway's X-Forwarded-* headers and then checked against an allow-list of hosts. A
 * forged Host header can therefore never steer a redirect or a token exchange to another site.
 */
export class HttpError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message?: string,
  ) {
    super(message ?? code);
    this.name = "HttpError";
  }
}

export interface PublicOrigin {
  origin: string;
  /** host including port, as sent by the browser */
  host: string;
  hostname: string;
  protocol: "http" | "https";
  secure: boolean;
}

const HOSTNAME = /^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$/;

function first(value: string | null): string | undefined {
  const item = value?.split(",")[0]?.trim();
  return item ? item : undefined;
}

export function resolvePublicOrigin(
  headers: { get(name: string): string | null },
  allowedHosts: readonly string[],
): PublicOrigin {
  const rawHost = (first(headers.get("x-forwarded-host")) ?? first(headers.get("host")) ?? "").toLowerCase();
  const protoHeader = first(headers.get("x-forwarded-proto"))?.toLowerCase() ?? "http";
  if (protoHeader !== "http" && protoHeader !== "https") throw new HttpError(400, "invalid_proto");

  const match = /^([^:]+)(?::(\d{1,5}))?$/.exec(rawHost);
  const hostname = match?.[1];
  if (!hostname || !HOSTNAME.test(hostname)) throw new HttpError(400, "invalid_host");
  if (!allowedHosts.includes(hostname)) throw new HttpError(400, "host_not_allowed");

  return {
    origin: `${protoHeader}://${rawHost}`,
    host: rawHost,
    hostname,
    protocol: protoHeader,
    secure: protoHeader === "https",
  };
}
