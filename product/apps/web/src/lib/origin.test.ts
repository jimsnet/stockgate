import { describe, expect, it } from "vitest";
import { assertCsrfSafe } from "./csrf";
import { HttpError, resolvePublicOrigin } from "./origin";

function headers(values: Record<string, string>) {
  const map = new Map(Object.entries(values).map(([k, v]) => [k.toLowerCase(), v]));
  return { get: (name: string) => map.get(name.toLowerCase()) ?? null };
}

const ALLOWED = ["localhost", "stockgate.flagestrator.com"];

describe("resolvePublicOrigin", () => {
  it("prefers the gateway's forwarded headers", () => {
    const o = resolvePublicOrigin(
      headers({ "x-forwarded-host": "Stockgate.Flagestrator.com", "x-forwarded-proto": "https", host: "web:3000" }),
      ALLOWED,
    );
    expect(o).toMatchObject({ origin: "https://stockgate.flagestrator.com", secure: true, hostname: "stockgate.flagestrator.com" });
  });

  it("falls back to Host and keeps the port in the origin", () => {
    const o = resolvePublicOrigin(headers({ host: "localhost:3000" }), ALLOWED);
    expect(o).toMatchObject({ origin: "http://localhost:3000", hostname: "localhost", secure: false });
  });

  it("uses only the first value of a proxy chain", () => {
    const o = resolvePublicOrigin(headers({ "x-forwarded-host": "localhost, evil.example" }), ALLOWED);
    expect(o.origin).toBe("http://localhost");
  });

  it.each(["evil.example", "localhost.evil.example", "evil.example:80", "", "[::1]", "a b", "loc@lhost"])(
    "refuses host %j",
    (host) => {
      expect(() => resolvePublicOrigin(headers({ host }), ALLOWED)).toThrow(HttpError);
    },
  );

  it("refuses unknown protocols", () => {
    expect(() => resolvePublicOrigin(headers({ host: "localhost", "x-forwarded-proto": "javascript" }), ALLOWED)).toThrow(
      /invalid_proto/,
    );
  });
});

describe("assertCsrfSafe", () => {
  const ORIGIN = "https://stockgate.flagestrator.com";
  const post = (h: Record<string, string>) => ({ method: "POST", headers: headers(h) });

  it("never blocks safe methods", () => {
    expect(() => assertCsrfSafe({ method: "GET", headers: headers({ "sec-fetch-site": "cross-site" }) }, ORIGIN)).not.toThrow();
  });

  it("accepts a same-origin call carrying the custom header", () => {
    expect(() => assertCsrfSafe(post({ origin: ORIGIN, "x-wms-csrf": "1", "sec-fetch-site": "same-origin" }), ORIGIN)).not.toThrow();
  });

  it("rejects cross-site fetch metadata, foreign origins and a missing header", () => {
    expect(() => assertCsrfSafe(post({ "sec-fetch-site": "cross-site", "x-wms-csrf": "1" }), ORIGIN)).toThrow(/csrf_cross_site/);
    expect(() => assertCsrfSafe(post({ origin: "https://evil.example", "x-wms-csrf": "1" }), ORIGIN)).toThrow(/origin_mismatch/);
    expect(() => assertCsrfSafe(post({ origin: ORIGIN }), ORIGIN)).toThrow(/header_missing/);
  });

  it("form mode needs a matching Origin instead of the header", () => {
    const form = { requireHeader: false };
    expect(() => assertCsrfSafe(post({ origin: ORIGIN }), ORIGIN, form)).not.toThrow();
    expect(() => assertCsrfSafe(post({}), ORIGIN, form)).toThrow(/origin_missing/);
    expect(() => assertCsrfSafe(post({ origin: "null" }), ORIGIN, form)).toThrow(/origin_mismatch/);
  });
});
