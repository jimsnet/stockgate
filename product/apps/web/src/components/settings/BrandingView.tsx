"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { useId, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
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
      <p className="field-hint">
        {t.rich("branding.themesMoved", { link: (chunks) => <Link href="/app/settings/themes">{chunks}</Link> })}
      </p>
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
