"use client";

import { useTranslations } from "next-intl";
import { useId, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { COLOR_KEYS, isColor, isFontStack, isLength, parseTheme, themeVars, type ColorKey, type Theme } from "@/lib/theme";
import { Icon } from "../Icon";
import { IDLE, LoadState, run, SaveStatus, type Save, type SaveState } from "./save";
import { useBranding, useDraft, type AssetKind, type BrandingRecord } from "./useBranding";

const MAX_UPLOAD_BYTES = 2 * 1024 * 1024;
const ACCEPT: Record<AssetKind, string> = {
  logo: "image/png,image/jpeg,image/webp",
  favicon: "image/png,image/webp,image/x-icon,image/vnd.microsoft.icon,.ico",
};

export function BrandingView() {
  const t = useTranslations("settings");
  const { record, loadError, reload, patch, upload, remove } = useBranding();

  if (!record) return <LoadState error={loadError} onRetry={reload} />;
  return (
    <div className="settings">
      <NamesForm record={record} onSave={patch} />
      <section className="settings-section" aria-labelledby="branding-images">
        <h2 id="branding-images" className="section-title">
          {t("branding.imagesTitle")}
        </h2>
        <p className="field-hint">{t("branding.imagesHint")}</p>
        <div className="asset-grid">
          <AssetCard kind="logo" url={record.logo_url} onUpload={upload} onRemove={remove} />
          <AssetCard kind="favicon" url={record.favicon_url} onUpload={upload} onRemove={remove} />
        </div>
      </section>
      <ThemeForm record={record} onSave={patch} />
    </div>
  );
}

// --- names ---------------------------------------------------------------------------------------

type Names = { product_name: string; company_name: string; support_url: string };

const namesOf = (record: BrandingRecord): Names => ({
  product_name: record.product_name,
  company_name: record.company_name,
  support_url: record.support_url ?? "",
});

function NamesForm({ record, onSave }: { record: BrandingRecord; onSave: Save }) {
  const t = useTranslations("settings");
  const { draft: values, setDraft: setValues, reset } = useDraft(namesOf(record), record.version);
  const [state, setState] = useState<SaveState>(IDLE);
  const ids = { product: useId(), company: useId(), support: useId(), scheme: useId() };

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const body: Record<string, unknown> = {};
    const product = values.product_name.trim();
    const company = values.company_name.trim();
    const support = values.support_url.trim();
    if (product !== record.product_name) body.product_name = product;
    if (company !== record.company_name) body.company_name = company;
    if (support !== (record.support_url ?? "")) body.support_url = support === "" ? null : support;
    await run(setState, async () => {
      if (Object.keys(body).length) reset(namesOf(await onSave(body)));
    });
  }

  return (
    <form className="settings-section settings-narrow" aria-labelledby="branding-names" onSubmit={(e) => void submit(e)}>
      <h2 id="branding-names" className="section-title">
        {t("branding.namesTitle")}
      </h2>
      <SaveStatus state={state} />
      <div className="field">
        <label htmlFor={ids.product} className="field-label">
          {t("branding.productName")}
          <span aria-hidden="true"> *</span>
        </label>
        <input
          id={ids.product}
          className="input"
          required
          maxLength={200}
          value={values.product_name}
          aria-describedby={`${ids.product}-hint`}
          onChange={(e) => setValues((v) => ({ ...v, product_name: e.target.value }))}
        />
        <p id={`${ids.product}-hint`} className="field-hint">
          {t("branding.productNameHint")}
        </p>
      </div>
      <div className="field">
        <label htmlFor={ids.company} className="field-label">
          {t("branding.companyName")}
          <span aria-hidden="true"> *</span>
        </label>
        <input
          id={ids.company}
          className="input"
          required
          maxLength={200}
          value={values.company_name}
          aria-describedby={`${ids.company}-hint`}
          onChange={(e) => setValues((v) => ({ ...v, company_name: e.target.value }))}
        />
        <p id={`${ids.company}-hint`} className="field-hint">
          {t("branding.companyNameHint")}
        </p>
      </div>
      <div className="field">
        <label htmlFor={ids.support} className="field-label">
          {t("branding.supportUrl")}
        </label>
        <input
          id={ids.support}
          className="input"
          type="url"
          inputMode="url"
          maxLength={500}
          pattern="https?://.+"
          dir="ltr"
          placeholder="https://"
          value={values.support_url}
          aria-describedby={`${ids.support}-hint`}
          onChange={(e) => setValues((v) => ({ ...v, support_url: e.target.value }))}
        />
        <p id={`${ids.support}-hint`} className="field-hint">
          {t("branding.supportUrlHint")}
        </p>
      </div>
      <div className="field">
        <label htmlFor={ids.scheme} className="field-label">
          {t("branding.qrScheme")}
        </label>
        <input id={ids.scheme} className="input code" readOnly value={record.qr_uri_scheme} aria-describedby={`${ids.scheme}-hint`} />
        <p id={`${ids.scheme}-hint`} className="field-hint">
          {t("branding.qrSchemeHint")}
        </p>
      </div>
      <div className="form-actions">
        <button type="submit" className="button button-primary" disabled={state.busy} aria-busy={state.busy || undefined}>
          {state.busy ? t("saving") : t("save")}
        </button>
      </div>
    </form>
  );
}

// --- logo and favicon ----------------------------------------------------------------------------

function AssetCard({
  kind,
  url,
  onUpload,
  onRemove,
}: {
  kind: AssetKind;
  url: string | null;
  onUpload: (kind: AssetKind, file: File) => Promise<unknown>;
  onRemove: (kind: AssetKind) => Promise<unknown>;
}) {
  const t = useTranslations("settings");
  const input = useRef<HTMLInputElement>(null);
  const inputId = useId();
  const [state, setState] = useState<SaveState>(IDLE);

  async function choose(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = ""; // choosing the same file again must fire change again
    if (!file) return;
    if (file.size > MAX_UPLOAD_BYTES) {
      setState({ busy: false, saved: false, error: new ApiError(413, "IMAGE_TOO_LARGE") });
      return;
    }
    await run(setState, () => onUpload(kind, file));
  }

  return (
    <div className="asset-card">
      <h3 className="asset-title">{t(`branding.${kind}`)}</h3>
      <div className={`asset-preview asset-preview-${kind}`}>
        {url ? (
          // eslint-disable-next-line @next/next/no-img-element -- same-site path served by the platform service
          <img src={url} alt={t(`branding.${kind}Alt`)} />
        ) : (
          <span className="field-hint">{t("branding.noImage")}</span>
        )}
      </div>
      <p className="field-hint">{t(`branding.${kind}Hint`)}</p>
      <SaveStatus state={state} />
      <div className="asset-actions">
        <input
          ref={input}
          id={inputId}
          type="file"
          accept={ACCEPT[kind]}
          className="visually-hidden"
          tabIndex={-1}
          aria-hidden="true"
          onChange={(e) => void choose(e)}
        />
        <button
          type="button"
          className="button button-secondary button-small"
          disabled={state.busy}
          aria-busy={state.busy || undefined}
          onClick={() => input.current?.click()}
        >
          {state.busy ? t("branding.uploading") : url ? t("branding.replace") : t("branding.upload")}
        </button>
        {url ? (
          <button
            type="button"
            className="button button-secondary button-small"
            disabled={state.busy}
            onClick={() => void run(setState, () => onRemove(kind))}
          >
            {t("branding.remove")}
          </button>
        ) : null}
      </div>
    </div>
  );
}

// --- theme ---------------------------------------------------------------------------------------

function ThemeForm({ record, onSave }: { record: BrandingRecord; onSave: Save }) {
  const t = useTranslations("settings");
  const { draft, setDraft, reset } = useDraft<Theme>(record.theme, record.version);
  const [state, setState] = useState<SaveState>(IDLE);

  const valid = parseTheme(draft);
  const changed = JSON.stringify(draft) !== JSON.stringify(record.theme);
  const setColor = (key: ColorKey, value: string) => setDraft((d) => ({ ...d, color: { ...d.color, [key]: value } }));
  const setRadius = (key: "sm" | "md" | "lg", value: string) => setDraft((d) => ({ ...d, radius: { ...d.radius, [key]: value } }));
  const setType = (patch: Partial<Theme["typography"]>) => setDraft((d) => ({ ...d, typography: { ...d.typography, ...patch } }));

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!valid) return;
    await run(setState, async () => {
      if (changed) reset((await onSave({ theme: valid })).theme);
    });
  }

  return (
    <form className="settings-section" aria-labelledby="branding-theme" onSubmit={(e) => void submit(e)}>
      <h2 id="branding-theme" className="section-title">
        {t("branding.themeTitle")}
      </h2>
      <p className="field-hint">{t("branding.themeHint")}</p>
      <div className="theme-editor">
        <div className="theme-fields">
          <fieldset className="fieldset">
            <legend className="field-label">{t("branding.colors")}</legend>
            <div className="color-grid">
              {COLOR_KEYS.map((key) => (
                <ColorField key={key} label={t(`branding.color.${key}`)} value={draft.color[key]} onChange={(v) => setColor(key, v)} />
              ))}
            </div>
          </fieldset>
          <fieldset className="fieldset">
            <legend className="field-label">{t("branding.shape")}</legend>
            <div className="color-grid">
              {(["sm", "md", "lg"] as const).map((key) => (
                <TextField
                  key={key}
                  label={t(`branding.radius.${key}`)}
                  value={draft.radius[key]}
                  valid={isLength(draft.radius[key])}
                  onChange={(v) => setRadius(key, v)}
                />
              ))}
              <div className="field">
                <label className="field-label" htmlFor="theme-base-size">
                  {t("branding.baseSize")}
                </label>
                <input
                  id="theme-base-size"
                  className="input"
                  type="number"
                  min={12}
                  max={24}
                  value={draft.typography.baseSizePx}
                  onChange={(e) => setType({ baseSizePx: Number(e.target.value) })}
                />
              </div>
              <div className="field">
                <label className="field-label" htmlFor="theme-mode">
                  {t("branding.mode")}
                </label>
                <select
                  id="theme-mode"
                  className="select"
                  value={draft.mode}
                  onChange={(e) => setDraft((d) => ({ ...d, mode: e.target.value === "dark" ? "dark" : "light" }))}
                >
                  <option value="light">{t("branding.modeLight")}</option>
                  <option value="dark">{t("branding.modeDark")}</option>
                </select>
              </div>
            </div>
          </fieldset>
          <fieldset className="fieldset">
            <legend className="field-label">{t("branding.fonts")}</legend>
            <TextField
              label={t("branding.fontSans")}
              value={draft.typography.fontSans}
              valid={isFontStack(draft.typography.fontSans)}
              onChange={(v) => setType({ fontSans: v })}
            />
            <TextField
              label={t("branding.fontDisplay")}
              value={draft.typography.fontDisplay}
              valid={isFontStack(draft.typography.fontDisplay)}
              onChange={(v) => setType({ fontDisplay: v })}
            />
            <p className="field-hint">{t("branding.fontsHint")}</p>
          </fieldset>
        </div>
        <ThemePreview theme={valid ?? record.theme} productName={record.product_name} logoUrl={record.logo_url} />
      </div>
      {!valid ? (
        <p className="banner banner-warning" role="status">
          <Icon name="warning" size={20} />
          <span>{t("branding.themeInvalid")}</span>
        </p>
      ) : null}
      <SaveStatus state={state} />
      <div className="form-actions">
        <button type="button" className="button button-secondary" disabled={!changed || state.busy} onClick={() => reset(record.theme)}>
          {t("branding.discard")}
        </button>
        <button type="submit" className="button button-primary" disabled={!valid || state.busy} aria-busy={state.busy || undefined}>
          {state.busy ? t("saving") : t("save")}
        </button>
      </div>
    </form>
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
function ThemePreview({ theme, productName, logoUrl }: { theme: Theme; productName: string; logoUrl: string | null }) {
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