import type { WebConfig } from "./config";
import { THEME_ID } from "./constants";
import { DEFAULT_LOCALE, isLocale, type Locale } from "./locales";
import type { PublicOrigin } from "./origin";
import { FALLBACK_THEME, parseTheme, type Theme } from "./theme";

export interface Branding {
  /** empty string when unknown; the UI then shows the translated generic fallback and an admin warning */
  productName: string;
  companyName: string;
  logoUrl: string | null;
  faviconUrl: string | null;
  supportUrl: string | null;
  theme: Theme;
  /** library id of `theme` (a preset key or a saved theme's id) */
  defaultThemeId: string;
}

export interface Bootstrap {
  tenantCode: string | null;
  defaultLocale: Locale;
  /** IANA zone for dates and times */
  timeZone: string;
  enabledLocales: Locale[];
  branding: Branding;
  version: string | null;
}

export interface BootstrapResult {
  data: Bootstrap;
  /** true when branding could not be loaded and neutral defaults are shown */
  degraded: boolean;
}

export const DEGRADED_BOOTSTRAP: Bootstrap = {
  tenantCode: null,
  defaultLocale: DEFAULT_LOCALE,
  timeZone: "UTC",
  enabledLocales: ["en", "hi", "ar"],
  branding: {
    productName: "",
    companyName: "",
    logoUrl: null,
    faviconUrl: null,
    supportUrl: null,
    theme: FALLBACK_THEME,
    defaultThemeId: "light",
  },
  version: null,
};

const TTL_MS = 30_000;
const TIMEOUT_MS = 3_000;
const cache = new Map<string, { data: Bootstrap; fresh: number }>();

function text(value: unknown, max = 200): string {
  return typeof value === "string" ? value.slice(0, max) : "";
}

/** Only same-origin paths are accepted for asset URLs: the service must not be able to point us elsewhere. */
function assetPath(value: unknown): string | null {
  return typeof value === "string" && /^\/[A-Za-z0-9._~/-]{1,200}$/.test(value) && !value.startsWith("//")
    ? value
    : null;
}

/** A zone this runtime knows, else UTC (formatting with an unknown zone would throw on every page). */
export function knownTimeZone(value: unknown): string {
  if (typeof value !== "string" || value.length > 64) return "UTC";
  try {
    new Intl.DateTimeFormat("en", { timeZone: value });
    return value;
  } catch {
    return "UTC";
  }
}

function link(value: unknown): string | null {
  if (typeof value !== "string") return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.toString() : null;
  } catch {
    return null;
  }
}

export function parseBootstrap(body: unknown): Bootstrap | null {
  if (typeof body !== "object" || body === null) return null;
  const b = body as Record<string, unknown>;
  const branding = b.branding as Record<string, unknown> | undefined;
  if (!branding || typeof branding.product_name !== "string" || branding.product_name === "") return null;

  const locales = Array.isArray(b.locales)
    ? b.locales.map((l) => (l as { code?: unknown } | null)?.code).filter(isLocale)
    : [];
  const enabled: Locale[] = locales.length ? [...new Set(locales)] : DEGRADED_BOOTSTRAP.enabledLocales;
  const defaultLocale = isLocale(b.default_locale) && enabled.includes(b.default_locale) ? b.default_locale : DEFAULT_LOCALE;

  return {
    tenantCode: text(b.tenant_code, 64) || null,
    defaultLocale,
    timeZone: knownTimeZone(b.default_timezone),
    enabledLocales: enabled,
    branding: {
      productName: text(branding.product_name),
      companyName: text(branding.company_name),
      logoUrl: assetPath(branding.logo_url),
      faviconUrl: assetPath(branding.favicon_url),
      supportUrl: link(branding.support_url),
      // a theme the platform sent but we do not accept is replaced, not partially applied
      theme: parseTheme(branding.theme) ?? FALLBACK_THEME,
      defaultThemeId: typeof branding.default_theme_id === "string" && THEME_ID.test(branding.default_theme_id) ? branding.default_theme_id : "light",
    },
    version: text(b.version, 64) || null,
  };
}

/**
 * Branding for the host the browser used. Cached briefly in-process; if the platform service is
 * unreachable the last good copy is served, and only when there is none are neutral defaults used.
 */
export async function loadBootstrap(
  config: WebConfig,
  origin: PublicOrigin,
  fetchImpl: typeof fetch = fetch,
  now: number = Date.now(),
): Promise<BootstrapResult> {
  const hit = cache.get(origin.hostname);
  if (hit && now - hit.fresh < TTL_MS) return { data: hit.data, degraded: false };

  try {
    const response = await fetchImpl(`${config.serviceBaseUrl("platform")}/api/platform/v1/bootstrap`, {
      headers: { "x-forwarded-host": origin.host, accept: "application/json" },
      signal: AbortSignal.timeout(TIMEOUT_MS),
      cache: "no-store",
    });
    if (!response.ok) throw new Error(`bootstrap returned ${response.status}`);
    const parsed = parseBootstrap(await response.json());
    if (!parsed) throw new Error("bootstrap response was not usable");
    cache.set(origin.hostname, { data: parsed, fresh: now });
    return { data: parsed, degraded: false };
  } catch {
    if (hit) return { data: hit.data, degraded: false };
    return { data: DEGRADED_BOOTSTRAP, degraded: true };
  }
}

export function clearBootstrapCache(): void {
  cache.clear();
}
