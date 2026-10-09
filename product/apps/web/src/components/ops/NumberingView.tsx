"use client";

import { useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import { api } from "@/lib/api";
import { useDates, useLoad } from "./data";
import { ErrorBanner, Loading } from "./ui";

interface Saved {
  version: number;
  updated_at: string | null;
}

type Formats = Record<string, string>;

interface FieldDef {
  name: string;
  /** what a valid value looks like */
  pattern: RegExp;
  max: number;
  /** a code made with the value */
  example: (f: Formats) => string;
}

const PREFIX = /^[A-Z][A-Z0-9]{0,5}$/;
const MARKER = /^[A-Z]{1,3}$/;

const DOCUMENTS: FieldDef[] = ["receipt", "inspection", "issue", "production", "transfer", "correction", "dispatch"].map((name) => ({
  name,
  pattern: PREFIX,
  max: 6,
  example: (f) => `${f[name]}-000001`,
}));

const today = () => new Date().toISOString().slice(0, 10).replaceAll("-", "");

const STOCK: FieldDef[] = [
  { name: "pack", pattern: PREFIX, max: 6, example: (f) => `${f.pack}-000002` },
  { name: "group", pattern: MARKER, max: 3, example: (f) => `${f.pack}-000002-${f.group}1` },
  { name: "unit", pattern: MARKER, max: 3, example: (f) => `${f.pack}-000002-${f.unit}3` },
  { name: "lot", pattern: PREFIX, max: 6, example: (f) => `${f.lot}-${today()}-001` },
];

/** Code numbering: one convention for every stage, which the tenant's administrators can change. */
export function NumberingView() {
  const t = useTranslations("ops.numbering");
  return (
    <div className="settings-narrow">
      <p className="field-hint">{t("intro")}</p>
      <NumberingForm id="documents" resource="workflow/v1/numbering" fields={DOCUMENTS} unique={DOCUMENTS.map((f) => f.name)} />
      <NumberingForm id="stock" resource="inventory/v1/numbering" fields={STOCK} unique={["pack", "lot"]} uniqueToo={["group", "unit"]} />
    </div>
  );
}

function NumberingForm({
  id,
  resource,
  fields,
  unique,
  uniqueToo = [],
}: {
  id: "documents" | "stock";
  resource: string;
  fields: FieldDef[];
  /** fields that must all differ (and likewise ``uniqueToo``) */
  unique: string[];
  uniqueToo?: string[];
}) {
  const t = useTranslations("ops.numbering");
  const dates = useDates();
  const base = useId();
  const { data, setData, error, reload } = useLoad<Formats & Saved>(resource);
  const [values, setValues] = useState<Formats | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const pick = (d: Formats) => Object.fromEntries(fields.map((f) => [f.name, d[f.name] ?? ""]));

  useEffect(() => {
    if (data) setValues(pick(data));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data || !values) return <Loading />;

  const clash = (name: string) => {
    for (const group of [unique, uniqueToo]) {
      if (group.includes(name) && group.some((other) => other !== name && values[other] === values[name])) return true;
    }
    return false;
  };
  const invalid = (f: FieldDef) => !f.pattern.test(values[f.name] ?? "") || clash(f.name);
  const ok = fields.every((f) => !invalid(f));
  const dirty = JSON.stringify(values) !== JSON.stringify(pick(data));

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!values || !data) return;
    setBusy(true);
    setSaved(false);
    setSaveError(null);
    try {
      setData(await api<Formats & Saved>(resource, { method: "PUT", body: values, version: data.version }));
      setSaved(true);
    } catch (failure) {
      setSaveError(failure);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="settings-section" aria-labelledby={`${base}-title`} onSubmit={(e) => void submit(e)}>
      <h2 id={`${base}-title`} className="section-title">
        {t(`${id}.title`)}
      </h2>
      <p className="field-hint">{t(`${id}.intro`)}</p>
      <div aria-live="polite" className="live">
        {saved ? (
          <p className="banner banner-info" role="status">
            {t("saved")}
          </p>
        ) : null}
        <ErrorBanner error={saveError} />
      </div>
      <table className="data-table numbering-table">
        <thead>
          <tr>
            <th scope="col">{t("stage")}</th>
            <th scope="col">{t(id === "documents" ? "prefix" : "prefixOrMarker")}</th>
            <th scope="col">{t("example")}</th>
          </tr>
        </thead>
        <tbody>
          {fields.map((f) => {
            const inputId = `${base}-${f.name}`;
            const bad = invalid(f);
            return (
              <tr key={f.name}>
                <th scope="row">
                  <label htmlFor={inputId}>{t(`${id}.${f.name}.label`)}</label>
                  <span className="cell-meta">{t(`${id}.${f.name}.hint`)}</span>
                </th>
                <td data-label={t("prefix")}>
                  <input
                    id={inputId}
                    className="input input-code numbering-input"
                    value={values[f.name]}
                    maxLength={f.max}
                    required
                    aria-invalid={bad || undefined}
                    aria-describedby={bad ? `${inputId}-error` : undefined}
                    onChange={(e) => setValues({ ...values, [f.name]: e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, "") })}
                  />
                  {bad ? (
                    <span id={`${inputId}-error`} className="field-error">
                      {clash(f.name) ? t("duplicate") : t(f.pattern === MARKER ? "markerRule" : "prefixRule")}
                    </span>
                  ) : null}
                </td>
                <td data-label={t("example")} className="code">
                  {bad ? "—" : f.example(values)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="field-hint">{t("appliesFromNow")}</p>
      {data.updated_at ? <p className="field-hint">{t("lastChanged", { when: dates.dateTime(data.updated_at) })}</p> : null}
      <div className="form-actions">
        <button type="submit" className="button button-primary" disabled={busy || !dirty || !ok} aria-busy={busy || undefined}>
          {busy ? t("saving") : t("save")}
        </button>
      </div>
    </form>
  );
}
