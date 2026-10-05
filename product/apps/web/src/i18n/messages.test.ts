import { describe, expect, it } from "vitest";
import en from "../../messages/en.json";
import hi from "../../messages/hi.json";
import ar from "../../messages/ar.json";
import { LOGIN_ERROR_CODES } from "@/lib/handlers";
import { LOCALES } from "@/lib/locales";
import { MODULES, ROLES } from "@/lib/nav";

const catalogs: Record<string, unknown> = { en, hi, ar };

function flatten(value: unknown, prefix = ""): Map<string, string> {
  const out = new Map<string, string>();
  if (typeof value === "string") out.set(prefix, value);
  else if (value && typeof value === "object") {
    for (const [key, inner] of Object.entries(value)) {
      for (const [k, v] of flatten(inner, prefix ? `${prefix}.${key}` : key)) out.set(k, v);
    }
  }
  return out;
}

/** Names of ICU arguments, e.g. "{product}" and "{count, plural, ...}" -> ["count", "product"] */
function placeholders(message: string): string[] {
  return [...new Set([...message.matchAll(/\{\s*([A-Za-z_]\w*)\s*[,}]/g)].map((m) => m[1]!))].sort();
}

const reference = flatten(en);

describe("message catalogs", () => {
  it("has one catalog for every supported locale", () => {
    expect(Object.keys(catalogs).sort()).toEqual([...LOCALES].sort());
  });

  it.each(["hi", "ar"])("%s has exactly the same keys as English", (locale) => {
    const keys = [...flatten(catalogs[locale]).keys()].sort();
    expect(keys).toEqual([...reference.keys()].sort());
  });

  it.each(["hi", "ar"])("%s keeps the same placeholders for every message", (locale) => {
    const translated = flatten(catalogs[locale]);
    for (const [key, message] of reference) {
      expect(placeholders(translated.get(key) ?? ""), `${locale}:${key}`).toEqual(placeholders(message));
    }
  });

  it.each(["en", "hi", "ar"])("%s has no empty messages", (locale) => {
    for (const [key, message] of flatten(catalogs[locale])) {
      expect(message.trim().length, `${locale}:${key}`).toBeGreaterThan(0);
    }
  });

  it.each(["hi", "ar"])("%s is actually translated", (locale) => {
    const translated = flatten(catalogs[locale]);
    const same = [...reference].filter(([k, v]) => translated.get(k) === v).map(([k]) => k);
    expect(same).toEqual([]);
  });

  it("does not hardcode any brand: copy uses the {product} placeholder", () => {
    for (const locale of Object.keys(catalogs)) {
      for (const [key, message] of flatten(catalogs[locale])) {
        expect(message, `${locale}:${key}`).not.toMatch(/stockgate|flagestrator/i);
      }
    }
  });

  it("covers every module, role and sign-in error the code can produce", () => {
    for (const m of MODULES) {
      for (const k of [`nav.${m.id}`, `modules.${m.id}.description`, `modules.${m.id}.emptyTitle`, `modules.${m.id}.emptyBody`]) {
        expect(reference.has(k), k).toBe(true);
      }
    }
    for (const role of ROLES) expect(reference.has(`roles.${role}`), role).toBe(true);
    for (const code of LOGIN_ERROR_CODES) expect(reference.has(`login.errors.${code}`), code).toBe(true);
  });
});
