export const LOCALES = ["en", "hi", "ar"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "en";
export const LOCALE_COOKIE = "wms_locale";

export interface LocaleInfo {
  code: Locale;
  nativeName: string;
  dir: "ltr" | "rtl";
}

/** Names are in their own language on purpose: a user must be able to find theirs. */
export const LOCALE_INFO: Record<Locale, LocaleInfo> = {
  en: { code: "en", nativeName: "English", dir: "ltr" },
  hi: { code: "hi", nativeName: "हिन्दी", dir: "ltr" },
  ar: { code: "ar", nativeName: "العربية", dir: "rtl" },
};

export function isLocale(value: unknown): value is Locale {
  return typeof value === "string" && (LOCALES as readonly string[]).includes(value);
}

export function directionOf(locale: Locale): "ltr" | "rtl" {
  return LOCALE_INFO[locale].dir;
}
