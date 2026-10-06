/*
 * Applies the tenant's brand to the login pages.
 *
 * The page asks the same public bootstrap endpoint the web app uses (same origin, resolved by Host header),
 * validates every token with the same rules as apps/web/src/lib/theme.ts, and only then sets CSS custom
 * properties through the CSSOM. Nothing from the response is ever written as markup or CSS text, so a bad value
 * can at worst be ignored. If the request fails, the neutral defaults in wms.css stay in place.
 */
(function () {
  "use strict";

  var COLOR_KEYS = [
    "background", "foreground", "surface", "primary", "primaryForeground",
    "accent", "muted", "border", "danger", "success", "warning"
  ];
  var COLOR = /^(#[0-9a-fA-F]{3,8}|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*(,\s*(0|1|0?\.\d+)\s*)?\)|hsla?\(\s*\d{1,3}(deg)?\s*,\s*\d{1,3}%\s*,\s*\d{1,3}%\s*(,\s*(0|1|0?\.\d+)\s*)?\))$/;
  var LENGTH = /^\d{1,3}(\.\d{1,2})?(px|rem|em)$/;
  var FONT_STACK = /^[A-Za-z0-9 ,"'_-]{1,200}$/;

  function kebab(name) {
    return name.replace(/[A-Z]/g, function (c) { return "-" + c.toLowerCase(); });
  }

  function balancedQuotes(value) {
    var count = function (ch) { return value.split(ch).length - 1; };
    return count('"') % 2 === 0 && count("'") % 2 === 0;
  }

  /** Returns a map of CSS variable -> value, or null when anything is unacceptable. */
  function parseTheme(input) {
    if (!input || typeof input !== "object" || !input.color || !input.radius || !input.typography) return null;
    var vars = {};
    for (var i = 0; i < COLOR_KEYS.length; i++) {
      var key = COLOR_KEYS[i];
      var value = input.color[key];
      if (typeof value !== "string" || !COLOR.test(value)) return null;
      vars["--color-" + kebab(key)] = value;
    }
    var sizes = ["sm", "md", "lg"];
    for (var j = 0; j < sizes.length; j++) {
      var radius = input.radius[sizes[j]];
      if (typeof radius !== "string" || !LENGTH.test(radius)) return null;
      vars["--radius-" + sizes[j]] = radius;
    }
    var t = input.typography;
    var fonts = [t.fontSans, t.fontDisplay];
    for (var k = 0; k < fonts.length; k++) {
      if (typeof fonts[k] !== "string" || !FONT_STACK.test(fonts[k]) || !balancedQuotes(fonts[k])) return null;
    }
    if (typeof t.baseSizePx !== "number" || t.baseSizePx % 1 !== 0 || t.baseSizePx < 12 || t.baseSizePx > 24) return null;
    vars["--font-sans"] = t.fontSans;
    vars["--font-display"] = t.fontDisplay;
    vars["--base-size"] = t.baseSizePx + "px";
    vars["color-scheme"] = input.mode === "dark" ? "dark" : "light";
    return vars;
  }

  function reveal() {
    document.documentElement.classList.add("wms-ready");
  }

  function apply(data) {
    var root = document.documentElement;
    var branding = data && data.branding;
    if (!branding) return;

    var vars = parseTheme(branding.theme);
    if (vars) {
      Object.keys(vars).forEach(function (name) {
        root.style.setProperty(name, vars[name]);
      });
    }

    var name = document.getElementById("wms-brand-name");
    if (name && typeof branding.product_name === "string" && branding.product_name.length > 0 && branding.product_name.length <= 80) {
      name.textContent = branding.product_name;
      document.title = document.title.replace(document.body.getAttribute("data-fallback-name") || "\u0000", branding.product_name);
    }

    // Same-origin paths only (logo upload lands with the asset route); anything else is ignored.
    var logo = branding.logo_url;
    if (typeof logo === "string" && /^\/[^/\\]/.test(logo)) {
      var mark = document.querySelector(".wms-mark");
      if (mark) {
        var img = document.createElement("img");
        img.alt = "";
        img.src = logo;
        mark.textContent = "";
        mark.appendChild(img);
        mark.classList.add("wms-mark-image");
      }
    }
  }

  function start() {
    // Never leave the brand hidden if the request hangs.
    var timer = window.setTimeout(reveal, 1500);
    fetch("/api/platform/v1/bootstrap", { credentials: "omit", headers: { Accept: "application/json" } })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(apply)
      .catch(function () { /* defaults stay */ })
      .then(function () {
        window.clearTimeout(timer);
        reveal();
      });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
