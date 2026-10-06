"use client";

import { useTranslations } from "next-intl";
import { useId } from "react";
import { COLOR_KEYS, isColor, isFontStack, isLength, themeVars, type ColorKey, type Theme } from "@/lib/theme";

/** Token fields of a theme. Values are checked by parseTheme before anything is saved or shown in the app. */
export function ThemeFields({
  draft,
  setDraft,
  readOnly = false,
}: {
  draft: Theme;
  setDraft: (update: (draft: Theme) => Theme) => void;
  readOnly?: boolean;
}) {
  const t = useTranslations("settings.branding");
  const ids = { size: useId(), mode: useId() };
  const setColor = (key: ColorKey, value: string) => setDraft((d) => ({ ...d, color: { ...d.color, [key]: value } }));
  const setRadius = (key: "sm" | "md" | "lg", value: string) => setDraft((d) => ({ ...d, radius: { ...d.radius, [key]: value } }));
  const setType = (patch: Partial<Theme["typography"]>) => setDraft((d) => ({ ...d, typography: { ...d.typography, ...patch } }));

  return (
    <fieldset className="theme-fields" disabled={readOnly}>
      <fieldset className="fieldset">
        <legend className="field-label">{t("colors")}</legend>
        <div className="color-grid">
          {COLOR_KEYS.map((key) => (
            <ColorField key={key} label={t(`color.${key}`)} value={draft.color[key]} onChange={(v) => setColor(key, v)} />
          ))}
        </div>
      </fieldset>
      <fieldset className="fieldset">
        <legend className="field-label">{t("shape")}</legend>
        <div className="color-grid">
          {(["sm", "md", "lg"] as const).map((key) => (
            <TextField key={key} label={t(`radius.${key}`)} value={draft.radius[key]} valid={isLength(draft.radius[key])} onChange={(v) => setRadius(key, v)} />
          ))}
          <div className="field">
            <label className="field-label" htmlFor={ids.size}>
              {t("baseSize")}
            </label>
            <input
              id={ids.size}
              className="input"
              type="number"
              min={12}
              max={24}
              value={draft.typography.baseSizePx}
              onChange={(e) => setType({ baseSizePx: Number(e.target.value) })}
            />
          </div>
          <div className="field">
            <label className="field-label" htmlFor={ids.mode}>
              {t("mode")}
            </label>
            <select
              id={ids.mode}
              className="select"
              value={draft.mode}
              onChange={(e) => setDraft((d) => ({ ...d, mode: e.target.value === "dark" ? "dark" : "light" }))}
            >
              <option value="light">{t("modeLight")}</option>
              <option value="dark">{t("modeDark")}</option>
            </select>
          </div>
        </div>
      </fieldset>
      <fieldset className="fieldset">
        <legend className="field-label">{t("fonts")}</legend>
        <TextField label={t("fontSans")} value={draft.typography.fontSans} valid={isFontStack(draft.typography.fontSans)} onChange={(v) => setType({ fontSans: v })} />
        <TextField
          label={t("fontDisplay")}
          value={draft.typography.fontDisplay}
          valid={isFontStack(draft.typography.fontDisplay)}
          onChange={(v) => setType({ fontDisplay: v })}
        />
        <p className="field-hint">{t("fontsHint")}</p>
      </fieldset>
    </fieldset>
  );
}

/** #rgb / #rrggbb as #rrggbb for the native picker; other notations keep the text field only. */
function pickerValue(value: string): string | null {
  if (/^#[0-9a-fA-F]{6}$/.test(value)) return value.toLowerCase();
  if (/^#[0-9a-fA-F]{3}$/.test(value)) return `#${[...value.slice(1)].map((c) => c + c).join("")}`.toLowerCase();
  return null;
}

function ColorField({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  const t = useTranslations("settings.branding");
  const id = useId();
  const picker = pickerValue(value);
  return (
    <div className="field">
      <label htmlFor={id} className="field-label">
        {label}
      </label>
      <div className="color-input">
        {picker !== null ? (
          <input type="color" className="color-swatch" value={picker} aria-label={t("pick", { name: label })} onChange={(e) => onChange(e.target.value)} />
        ) : (
          // rgb()/hsl() values: the native picker only edits #rrggbb, so show the colour without it
          <span className="color-swatch" aria-hidden="true" style={{ background: isColor(value) ? value : undefined }} />
        )}
        <input
          id={id}
          className="input code"
          dir="ltr"
          spellCheck={false}
          maxLength={40}
          value={value}
          aria-invalid={!isColor(value) || undefined}
          onChange={(e) => onChange(e.target.value.trim())}
        />
      </div>
    </div>
  );
}

function TextField({ label, value, valid, onChange }: { label: string; value: string; valid: boolean; onChange: (value: string) => void }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id} className="field-label">
        {label}
      </label>
      <input
        id={id}
        className="input"
        dir="ltr"
        spellCheck={false}
        maxLength={200}
        value={value}
        aria-invalid={!valid || undefined}
        onChange={(e) => onChange(e.target.value)}
      />
    </div>
  );
}

/** A miniature of the app drawn with the draft theme (custom properties scoped to this box). */
export function ThemePreview({ theme, productName, logoUrl }: { theme: Theme; productName: string; logoUrl: string | null }) {
  const t = useTranslations("settings.branding.preview");
  const { "color-scheme": colorScheme, ...vars } = themeVars(theme);
  return (
    <div className="theme-preview" style={{ ...vars, colorScheme } as React.CSSProperties} aria-label={t("label")} role="figure">
      <div className="preview-bar">
        <span className="brand brand-md">
          {logoUrl ? (
            // eslint-disable-next-line @next/next/no-img-element -- same-site path served by the platform service
            <img className="brand-logo" src={logoUrl} alt="" height={32} />
          ) : null}
          <span className="brand-name">{productName}</span>
        </span>
      </div>
      <div className="preview-body">
        <div className="preview-card">
          <h3 className="preview-title">{t("title")}</h3>
          <p className="preview-text">{t("text")}</p>
          <div className="preview-row">
            <span className="badge badge-ok">{t("badgeOk")}</span>
            <span className="badge badge-muted">{t("badgeMuted")}</span>
          </div>
          <div className="preview-row">
            <button type="button" className="button button-primary button-small" tabIndex={-1}>
              {t("primary")}
            </button>
            <button type="button" className="button button-secondary button-small" tabIndex={-1}>
              {t("secondary")}
            </button>
          </div>
        </div>
        <p className="banner banner-warning">{t("warning")}</p>
        <p className="banner banner-danger">{t("danger")}</p>
      </div>
    </div>
  );
}
