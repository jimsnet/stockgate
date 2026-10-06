/**
 * Theme tokens -> CSS custom properties.
 *
 * The platform service already validates what admins store; the web app validates again before writing
 * anything into a <style> element (defence in depth: a compromised or older service must not be able to
 * inject CSS). Anything that fails validation is dropped and the neutral default is used instead.
 */

export interface Theme {
  color: Record<ColorKey, string>;
  radius: Record<"sm" | "md" | "lg", string>;
  typography: { fontSans: string; fontDisplay: string; baseSizePx: number };
  mode: "light" | "dark";
}

export const COLOR_KEYS = [
  "background",
  "foreground",
  "surface",
  "primary",
  "primaryForeground",
  "accent",
  "muted",
  "border",
  "danger",
  "success",
  "warning",
] as const;
export type ColorKey = (typeof COLOR_KEYS)[number];

const COLOR =
  /^(#[0-9a-fA-F]{3,8}|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*(,\s*(0|1|0?\.\d+)\s*)?\)|hsla?\(\s*\d{1,3}(deg)?\s*,\s*\d{1,3}%\s*,\s*\d{1,3}%\s*(,\s*(0|1|0?\.\d+)\s*)?\))$/;
const LENGTH = /^\d{1,3}(\.\d{1,2})?(px|rem|em)$/;
const FONT_STACK = /^[A-Za-z0-9 ,"'_-]{1,200}$/;

function balancedQuotes(value: string): boolean {
  const count = (ch: string) => value.split(ch).length - 1;
  return count('"') % 2 === 0 && count("'") % 2 === 0;
}

export const isColor = (value: unknown): value is string => typeof value === "string" && COLOR.test(value);
export const isLength = (value: unknown): value is string => typeof value === "string" && LENGTH.test(value);
export const isFontStack = (value: unknown): value is string =>
  typeof value === "string" && FONT_STACK.test(value) && balancedQuotes(value);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Returns a safe theme, or null when anything in it is not acceptable. */
export function parseTheme(input: unknown): Theme | null {
  if (!isRecord(input) || !isRecord(input.color) || !isRecord(input.radius) || !isRecord(input.typography)) {
    return null;
  }
  const color = {} as Record<ColorKey, string>;
  for (const key of COLOR_KEYS) {
    const value = input.color[key];
    if (!isColor(value)) return null;
    color[key] = value;
  }
  const radius = {} as Theme["radius"];
  for (const key of ["sm", "md", "lg"] as const) {
    const value = input.radius[key];
    if (!isLength(value)) return null;
    radius[key] = value;
  }
  const { fontSans, fontDisplay, baseSizePx } = input.typography;
  for (const font of [fontSans, fontDisplay]) {
    if (!isFontStack(font)) return null;
  }
  if (typeof baseSizePx !== "number" || !Number.isInteger(baseSizePx) || baseSizePx < 12 || baseSizePx > 24) {
    return null;
  }
  const mode = input.mode === "dark" ? "dark" : "light";
  return {
    color,
    radius,
    typography: { fontSans: fontSans as string, fontDisplay: fontDisplay as string, baseSizePx },
    mode,
  };
}

/**
 * Neutral structural defaults, used only when bootstrap is unavailable or its theme is rejected.
 * They are not a brand: tenants override every value.
 */
export const FALLBACK_THEME: Theme = {
  color: {
    background: "#f7f8fa",
    foreground: "#12141a",
    surface: "#ffffff",
    primary: "#0b6e4f",
    primaryForeground: "#ffffff",
    accent: "#c45d26",
    muted: "#e8ebf0",
    border: "#d5dae3",
    danger: "#b42318",
    success: "#1b7f4e",
    warning: "#a15c00",
  },
  radius: { sm: "4px", md: "8px", lg: "12px" },
  typography: {
    fontSans: '"IBM Plex Sans", "Noto Sans", system-ui, sans-serif',
    fontDisplay: '"IBM Plex Sans", "Noto Sans", system-ui, sans-serif',
    baseSizePx: 16,
  },
  mode: "light",
};

function kebab(name: string): string {
  return name.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`);
}

/** Custom properties for a theme. Only call with a Theme returned by parseTheme or FALLBACK_THEME. */
export function themeVars(theme: Theme): Record<string, string> {
  const vars: Record<string, string> = {};
  for (const key of COLOR_KEYS) vars[`--color-${kebab(key)}`] = theme.color[key];
  for (const key of ["sm", "md", "lg"] as const) vars[`--radius-${key}`] = theme.radius[key];
  vars["--font-sans"] = theme.typography.fontSans;
  vars["--font-display"] = theme.typography.fontDisplay;
  vars["--base-size"] = `${theme.typography.baseSizePx}px`;
  vars["color-scheme"] = theme.mode;
  return vars;
}

/** CSS text for :root. Only call with a Theme returned by parseTheme or FALLBACK_THEME. */
export function themeToCss(theme: Theme): string {
  const lines = Object.entries(themeVars(theme)).map(([name, value]) => `${name}:${value}`);
  return `:root{${lines.join(";")}}`;
}
