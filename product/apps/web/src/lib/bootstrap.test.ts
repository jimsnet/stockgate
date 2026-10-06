import { beforeEach, describe, expect, it, vi } from "vitest";
import { DEGRADED_BOOTSTRAP, clearBootstrapCache, loadBootstrap, parseBootstrap } from "./bootstrap";
import type { WebConfig } from "./config";
import type { PublicOrigin } from "./origin";
import { FALLBACK_THEME } from "./theme";

const config = { serviceBaseUrl: (s: string) => `http://svc-${s}:8000` } as unknown as WebConfig;
const origin: PublicOrigin = { origin: "http://localhost", host: "localhost", hostname: "localhost", protocol: "http", secure: false };

function body(overrides: Record<string, unknown> = {}) {
  return {
    tenant_code: "acme",
    default_locale: "hi",
    locales: [
      { code: "en", native_name: "English", dir: "ltr" },
      { code: "hi", native_name: "हिन्दी", dir: "ltr" },
      { code: "ar", native_name: "العربية", dir: "rtl" },
      { code: "fr", native_name: "Français", dir: "ltr" },
    ],
    branding: {
      product_name: "Widget Hub",
      company_name: "Acme Corp",
      logo_url: `/api/platform/v1/assets/logo-${"0".repeat(32)}.png`,
      favicon_url: null,
      support_url: "https://help.example.com/",
      theme: FALLBACK_THEME,
    },
    version: "2026-10-06T00:00:00+00:00",
    ...overrides,
  };
}

describe("parseBootstrap", () => {
  it("maps the platform response", () => {
    const parsed = parseBootstrap(body());
    expect(parsed).toMatchObject({
      tenantCode: "acme",
      defaultLocale: "hi",
      enabledLocales: ["en", "hi", "ar"], // 'fr' has no translations here, so it is dropped
      branding: { productName: "Widget Hub", companyName: "Acme Corp", logoUrl: `/api/platform/v1/assets/logo-${"0".repeat(32)}.png`, faviconUrl: null },
    });
  });

  it("refuses unusable payloads", () => {
    expect(parseBootstrap(null)).toBeNull();
    expect(parseBootstrap({})).toBeNull();
    expect(parseBootstrap(body({ branding: { product_name: "" } }))).toBeNull();
  });

  it("replaces an unacceptable theme instead of applying part of it", () => {
    const evil = structuredClone(FALLBACK_THEME);
    evil.color.primary = "red; background:url(//evil)";
    const parsed = parseBootstrap(body({ branding: { product_name: "X", theme: evil } }));
    expect(parsed?.branding.theme).toEqual(FALLBACK_THEME);
  });

  it("accepts only same-site asset paths and http(s) support links", () => {
    const parsed = parseBootstrap(
      body({
        branding: {
          product_name: "X",
          logo_url: "https://evil.example/logo.png",
          favicon_url: "//evil.example/x",
          support_url: "javascript:alert(1)",
          theme: FALLBACK_THEME,
        },
      }),
    );
    expect(parsed?.branding).toMatchObject({ logoUrl: null, faviconUrl: null, supportUrl: null });
  });

  it("uses the organisation's time zone when this runtime knows it", () => {
    expect(parseBootstrap(body({ default_timezone: "Asia/Kolkata" }))?.timeZone).toBe("Asia/Kolkata");
    expect(parseBootstrap(body({ default_timezone: "Mars/Olympus" }))?.timeZone).toBe("UTC");
    expect(parseBootstrap(body())?.timeZone).toBe("UTC");
  });

  it("falls back to English when the default locale is not enabled", () => {
    const parsed = parseBootstrap(body({ default_locale: "fr" }));
    expect(parsed?.defaultLocale).toBe("en");
  });
});

describe("loadBootstrap", () => {
  beforeEach(() => clearBootstrapCache());

  it("asks the platform service on behalf of the browser's host", async () => {
    const fetchImpl = vi.fn(async () => Response.json(body()));
    const result = await loadBootstrap(config, origin, fetchImpl as unknown as typeof fetch, 1000);
    expect(result.degraded).toBe(false);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://svc-platform:8000/api/platform/v1/bootstrap");
    expect((init.headers as Record<string, string>)["x-forwarded-host"]).toBe("localhost");
  });

  it("caches briefly, then refreshes", async () => {
    const fetchImpl = vi.fn(async () => Response.json(body()));
    const f = fetchImpl as unknown as typeof fetch;
    await loadBootstrap(config, origin, f, 1000);
    await loadBootstrap(config, origin, f, 20_000);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    await loadBootstrap(config, origin, f, 40_000);
    expect(fetchImpl).toHaveBeenCalledTimes(2);
  });

  it("serves the last good branding while the platform service is down", async () => {
    const good = vi.fn(async () => Response.json(body()));
    await loadBootstrap(config, origin, good as unknown as typeof fetch, 1000);
    const down = vi.fn(async () => new Response("no", { status: 503 }));
    const result = await loadBootstrap(config, origin, down as unknown as typeof fetch, 100_000);
    expect(result.degraded).toBe(false);
    expect(result.data.branding.productName).toBe("Widget Hub");
  });

  it("reports degraded neutral defaults when there is nothing to fall back to", async () => {
    const down = vi.fn(async () => {
      throw new Error("ECONNREFUSED");
    });
    const result = await loadBootstrap(config, origin, down as unknown as typeof fetch, 1000);
    expect(result).toEqual({ data: DEGRADED_BOOTSTRAP, degraded: true });
    expect(result.data.branding.productName).toBe(""); // no invented brand name
  });

  it("keeps hosts separate", async () => {
    const other: PublicOrigin = { ...origin, host: "other.example", hostname: "other.example" };
    const fetchImpl = vi.fn(async () => Response.json(body()));
    await loadBootstrap(config, origin, fetchImpl as unknown as typeof fetch, 1000);
    await loadBootstrap(config, other, fetchImpl as unknown as typeof fetch, 1000);
    expect(fetchImpl).toHaveBeenCalledTimes(2);
  });
});
