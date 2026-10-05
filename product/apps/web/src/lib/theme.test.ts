import { describe, expect, it } from "vitest";
import { FALLBACK_THEME, parseTheme, themeToCss } from "./theme";

function themeWith(path: string[], value: unknown): unknown {
  const copy = structuredClone(FALLBACK_THEME) as unknown as Record<string, unknown>;
  let node = copy;
  for (const key of path.slice(0, -1)) node = node[key] as Record<string, unknown>;
  node[path[path.length - 1]!] = value;
  return copy;
}

describe("parseTheme", () => {
  it("accepts the fallback theme unchanged", () => {
    expect(parseTheme(FALLBACK_THEME)).toEqual(FALLBACK_THEME);
  });

  it.each(["#fff", "#0b6e4f", "#0b6e4fcc", "rgb(1, 2, 3)", "rgba(1,2,3,.5)", "hsl(200, 50%, 40%)"])(
    "accepts color %s",
    (value) => {
      expect(parseTheme(themeWith(["color", "primary"], value))).not.toBeNull();
    },
  );

  it.each([
    "red; background:url(http://evil)",
    "url(http://evil)",
    "#fff}body{display:none",
    "expression(alert(1))",
    "var(--x)",
    "",
    "#12",
    "#fff\n",
    42,
    null,
  ])("rejects color %j", (value) => {
    expect(parseTheme(themeWith(["color", "primary"], value))).toBeNull();
  });

  it.each(["8", "8px; color:red", "calc(1px)", "-4px", "100%"])("rejects length %s", (value) => {
    expect(parseTheme(themeWith(["radius", "md"], value))).toBeNull();
  });

  it.each(["a;b", "x}y", "url(x)", '"Inter, sans', "a\nb", "<script>"])("rejects font stack %j", (value) => {
    expect(parseTheme(themeWith(["typography", "fontSans"], value))).toBeNull();
  });

  it("rejects out-of-range or non-integer base sizes and non-objects", () => {
    expect(parseTheme(themeWith(["typography", "baseSizePx"], 99))).toBeNull();
    expect(parseTheme(themeWith(["typography", "baseSizePx"], 16.5))).toBeNull();
    expect(parseTheme(null)).toBeNull();
    expect(parseTheme([])).toBeNull();
    expect(parseTheme({})).toBeNull();
  });

  it("drops unknown keys instead of passing them through", () => {
    const withExtra = themeWith(["color", "sneaky"], "#fff") as typeof FALLBACK_THEME;
    const parsed = parseTheme(withExtra);
    expect(parsed).not.toBeNull();
    expect(Object.keys(parsed!.color)).not.toContain("sneaky");
    expect(themeToCss(parsed!)).not.toContain("sneaky");
  });

  it("treats anything but 'dark' as light", () => {
    expect(parseTheme(themeWith(["mode"], "neon"))?.mode).toBe("light");
    expect(parseTheme(themeWith(["mode"], "dark"))?.mode).toBe("dark");
  });
});

describe("themeToCss", () => {
  it("emits kebab-case custom properties on :root", () => {
    const css = themeToCss(FALLBACK_THEME);
    expect(css.startsWith(":root{")).toBe(true);
    expect(css).toContain("--color-primary-foreground:#ffffff");
    expect(css).toContain("--radius-md:8px");
    expect(css).toContain("--base-size:16px");
    expect(css).toContain("color-scheme:light");
  });

  it("contains nothing that could end the rule early", () => {
    const css = themeToCss(FALLBACK_THEME);
    const body = css.slice(":root{".length, -1);
    expect(css.endsWith("}")).toBe(true);
    expect(body).not.toMatch(/[{}<]/);
  });
});
