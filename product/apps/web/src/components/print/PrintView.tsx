"use client";

import { useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { Icon } from "../Icon";
import { useDates, useLoad, useOpsError } from "../ops/data";
import type { LabelBatch } from "../ops/types";
import { ErrorBanner } from "../ops/ui";
import { parseValue, payload } from "../scan/parse";
import { ScanInput } from "../scan/ScanInput";
import { QrSvg } from "./QrSvg";

const LAYOUTS = ["small", "medium", "large", "sheet"] as const;
type Layout = (typeof LAYOUTS)[number];
const MAX = 500;
/** codes shown as chips; the rest are counted */
const CHIPS = 60;
const ADD_MODES = ["scan", "paste", "file", "series"] as const;
type AddMode = (typeof ADD_MODES)[number];
const ADD_ICONS: Record<AddMode, string> = { scan: "scan", paste: "edit", file: "inbound", series: "sliders" };

/** Page size per layout: label printers take one label per page; "sheet" is A4 with 3 × 8 labels. */
const PAGE: Record<Layout, string> = {
  small: "@page { size: 38mm 25mm; margin: 0; }",
  medium: "@page { size: 50mm 30mm; margin: 0; }",
  large: "@page { size: 100mm 50mm; margin: 0; }",
  sheet: "@page { size: A4; margin: 10mm 6mm; }",
};

interface PrintRecord {
  id: string;
  layout: string;
  copies: number;
  codes: string[];
  reprint: boolean;
  reason: string | null;
  printed_by: string;
  printed_at: string;
}

function split(text: string): string[] {
  return [...new Set(text.split(/[\s,;]+/).map((v) => v.trim()).filter(Boolean))];
}

/** A scanned QR (``wms://item/P-1``) or a typed code, as the code to print. */
const toCode = (value: string): string | null => parseValue(value.replace(/^"|"$/g, ""))?.code ?? null;

/** Codes from a CSV or text file: the first column of each row; a header row or other non-codes are skipped. */
export function codesFromFile(content: string): string[] {
  const codes = content.split(/\r?\n/).map((row) => toCode(row.split(/[,;\t]/)[0]?.trim() ?? ""));
  return codes.filter((c): c is string => c !== null && c.toLowerCase() !== "code");
}

/** ``base-from`` … ``base-to``: the codes inventory gives units serialised from a pack (``{pack}-{n}``). */
export function numbered(base: string, from: number, to: number): string[] {
  return Array.from({ length: Math.max(0, to - from + 1) }, (_, n) => `${base}-${from + n}`);
}

export function PrintView({ initialCodes }: { initialCodes: string[] }) {
  const t = useTranslations("print");
  const message = useOpsError();
  const dates = useDates();
  const ids = { codes: useId(), layout: useId(), copies: useId(), reason: useId(), file: useId(), base: useId(), from: useId(), to: useId() };
  const reasonRef = useRef<HTMLInputElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [text, setText] = useState(initialCodes.join("\n"));
  const [addNote, setAddNote] = useState<{ tone: "info" | "warning"; text: string } | null>(null);
  const [series, setSeries] = useState({ base: "", from: 1, to: 10 });
  const [layout, setLayout] = useState<Layout>("medium");
  const [copies, setCopies] = useState(1);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [batch, setBatch] = useState<LabelBatch | null>(null);
  const [printed, setPrinted] = useState(false);
  const [historyVersion, setHistoryVersion] = useState(0);
  const [addMode, setAddMode] = useState<AddMode>("scan");
  const [showReason, setShowReason] = useState(false);
  const { data: tenant } = useLoad<{ qr_uri_scheme: string | null }>("platform/v1/tenants/me");
  const scheme = tenant?.qr_uri_scheme ?? null;
  const values = split(text);
  const firstCode = values[0] ?? null;
  const { data: history } = useLoad<PrintRecord[]>(firstCode ? "qr/v1/labels/prints" : null, { code: firstCode ?? "", limit: 5, v: historyVersion });

  // A prepared batch prints once: printing again goes through the service, which records it as a reprint.
  useEffect(() => {
    const after = () => {
      setBatch((current) => {
        if (current) setPrinted(true);
        return null;
      });
      setHistoryVersion((n) => n + 1);
    };
    window.addEventListener("afterprint", after);
    return () => window.removeEventListener("afterprint", after);
  }, []);

  /** Appends codes not already listed; returns how many were new. */
  function addCodes(codes: string[]): number {
    const have = new Set(values);
    const fresh = [...new Set(codes)].filter((c) => !have.has(c));
    if (fresh.length) {
      setText((current) => [current.trim(), ...fresh].filter(Boolean).join("\n"));
      setBatch(null);
    }
    return fresh.length;
  }

  function scanned(raw: string) {
    const code = toCode(raw);
    if (!code) setAddNote({ tone: "warning", text: t("scanInvalid") });
    else if (addCodes([code]) === 0) setAddNote({ tone: "warning", text: t("alreadyListed", { code }) });
    else setAddNote({ tone: "info", text: t("added", { count: 1 }) });
  }

  async function imported(file: File) {
    const codes = codesFromFile(await file.text());
    setAddNote(codes.length ? { tone: "info", text: t("imported", { count: addCodes(codes), found: codes.length }) } : { tone: "warning", text: t("importEmpty") });
    if (fileRef.current) fileRef.current.value = "";
  }

  const baseCode = toCode(series.base);
  const seriesCount = Math.max(0, series.to - series.from + 1);
  const seriesOk = baseCode !== null && series.from >= 1 && seriesCount >= 1 && seriesCount <= MAX;

  async function prepare(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setPrinted(false);
    try {
      setBatch(
        await api<LabelBatch>("qr/v1/labels", {
          method: "POST",
          body: { values, layout, copies, ...(reason.trim() ? { reason: reason.trim() } : {}) },
        }),
      );
      setHistoryVersion((n) => n + 1);
    } catch (failure) {
      setBatch(null);
      setError(failure);
      if (failure instanceof ApiError && failure.code === "REPRINT_REASON_REQUIRED") reasonRef.current?.focus();
    } finally {
      setBusy(false);
    }
  }

  const reprintCodes = error instanceof ApiError && error.code === "REPRINT_REASON_REQUIRED" ? ((error.extras.codes as string[] | undefined) ?? []) : [];
  const unknown = error instanceof ApiError && error.code === "CODE_NOT_FOUND" ? ((error.extras.values as string[] | undefined) ?? []) : [];

  const remove = (code: string) => {
    setText(values.filter((v) => v !== code).join("\n"));
    setBatch(null);
  };
  const total = values.length * copies;
  const reasonOpen = showReason || reprintCodes.length > 0 || reason !== "";

  return (
    <div className="print">
      <form className="print-grid no-print" onSubmit={(e) => void prepare(e)}>
      <section className="settings-section print-codes" aria-labelledby="print-codes-title">
        <div className="print-section-head">
          <h2 id="print-codes-title" className="section-title">
            <span className="step-no" aria-hidden="true">1</span> {t("codes")}
          </h2>
          <span className={`count-pill${values.length > MAX ? " is-over" : ""}`}>{t("codesCount", { count: values.length, max: MAX })}</span>
        </div>
        <div className="segmented print-tabs" role="tablist" aria-label={t("addTitle")}>
          {ADD_MODES.map((m) => (
            <button
              key={m}
              type="button"
              role="tab"
              aria-selected={addMode === m}
              className={`button button-small ${addMode === m ? "button-primary" : "button-secondary"}`}
              onClick={() => setAddMode(m)}
            >
              <Icon name={ADD_ICONS[m]} size={18} /> {t(`addModes.${m}`)}
            </button>
          ))}
        </div>
        <div className="print-add" role="tabpanel">
        {addMode === "scan" ? <ScanInput label={t("scanAdd")} hint={t("scanAddHint")} onScan={scanned} /> : null}
        {addMode === "paste" ? (
        <div className="field">
          <label htmlFor={ids.codes} className="field-label">
            {t("pasteLabel")}
          </label>
          <textarea
            id={ids.codes}
            className="input input-code"
            rows={6}
            spellCheck={false}
            value={text}
            aria-describedby={`${ids.codes}-hint`}
            aria-invalid={values.length > MAX || undefined}
            onChange={(e) => {
              setText(e.target.value);
              setBatch(null);
            }}
          />
          <p id={`${ids.codes}-hint`} className="field-hint">
            {t("codesHint", { count: values.length, max: MAX })}
          </p>
        </div>
        ) : null}
        {addMode === "file" ? (
        <div className="field">
          <label htmlFor={ids.file} className="field-label">
            {t("importFile")}
          </label>
          <input
            id={ids.file}
            ref={fileRef}
            type="file"
            className="input"
            accept=".csv,.txt,text/csv,text/plain"
            aria-describedby={`${ids.file}-hint`}
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) void imported(file);
            }}
          />
          <p id={`${ids.file}-hint`} className="field-hint">
            {t("importHint")}
          </p>
        </div>
        ) : null}
        {addMode === "series" ? (
        <fieldset className="print-series">
          <legend className="visually-hidden">{t("seriesTitle")}</legend>
          <div className="form-grid print-series-grid">
            <div className="field">
              <label htmlFor={ids.base} className="field-label">
                {t("seriesBase")}
              </label>
              <input
                id={ids.base}
                className="input input-code"
                spellCheck={false}
                maxLength={90}
                value={series.base}
                aria-invalid={(series.base.trim() !== "" && baseCode === null) || undefined}
                onChange={(e) => setSeries((s) => ({ ...s, base: e.target.value }))}
              />
            </div>
            <div className="field">
              <label htmlFor={ids.from} className="field-label">
                {t("seriesFrom")}
              </label>
              <input
                id={ids.from}
                type="number"
                className="input"
                min={1}
                value={series.from}
                onChange={(e) => setSeries((s) => ({ ...s, from: Math.max(1, Math.floor(Number(e.target.value)) || 1) }))}
              />
            </div>
            <div className="field">
              <label htmlFor={ids.to} className="field-label">
                {t("seriesTo")}
              </label>
              <input
                id={ids.to}
                type="number"
                className="input"
                min={1}
                value={series.to}
                onChange={(e) => setSeries((s) => ({ ...s, to: Math.max(1, Math.floor(Number(e.target.value)) || 1) }))}
              />
            </div>
          </div>
          <p className="field-hint">
            {baseCode && seriesCount >= 1
              ? t("seriesPreview", { first: `${baseCode}-${series.from}`, last: `${baseCode}-${series.to}`, count: seriesCount })
              : t("seriesHint")}
          </p>
          <button
            type="button"
            className="button button-secondary"
            disabled={!seriesOk}
            onClick={() => {
              const codes = numbered(baseCode!, series.from, series.to);
              setAddNote({ tone: "info", text: t("added", { count: addCodes(codes) }) });
            }}
          >
            {t("seriesAdd", { count: seriesOk ? seriesCount : 0 })}
          </button>
        </fieldset>
        ) : null}
        </div>
        <div aria-live="polite" className="live">
          {addNote ? (
            <p className={`banner banner-${addNote.tone}`} role="status">
              {addNote.text}
            </p>
          ) : null}
        </div>
        {values.length === 0 ? (
          <p className="print-empty">{t("noCodes")}</p>
        ) : (
          <>
            <ul className="code-chips" aria-label={t("codes")}>
              {values.slice(0, CHIPS).map((code) => (
                <li key={code} className="code-chip">
                  <span className="code">{code}</span>
                  <button type="button" className="chip-remove" aria-label={t("removeCode", { code })} title={t("removeCode", { code })} onClick={() => remove(code)}>
                    <Icon name="close" size={14} />
                  </button>
                </li>
              ))}
              {values.length > CHIPS ? <li className="code-chip code-chip-more">{t("moreCodes", { count: values.length - CHIPS })}</li> : null}
            </ul>
            <button
              type="button"
              className="button button-secondary button-small print-clear"
              onClick={() => {
                setText("");
                setBatch(null);
              }}
            >
              <Icon name="trash" size={16} /> {t("clearCodes")}
            </button>
          </>
        )}
      </section>

      <section className="settings-section print-settings" aria-labelledby="print-settings-title">
        <h2 id="print-settings-title" className="section-title">
          <span className="step-no" aria-hidden="true">2</span> {t("settingsTitle")}
        </h2>
        <fieldset className="layout-choices">
          <legend className="field-label">{t("layout")}</legend>
          {LAYOUTS.map((l) => (
            <label key={l} className={`layout-choice${layout === l ? " is-selected" : ""}`}>
              <input type="radio" name={ids.layout} value={l} checked={layout === l} onChange={() => setLayout(l)} className="visually-hidden" />
              <span className={`layout-shape shape-${l}`} aria-hidden="true">
                <span className="layout-qr" />
              </span>
              <span className="layout-name">{t(`layoutNames.${l}`)}</span>
              <span className="cell-meta">{t(`layoutSizes.${l}`)}</span>
            </label>
          ))}
        </fieldset>
        <div className="field print-copies">
          <label htmlFor={ids.copies} className="field-label">
            {t("copies")}
          </label>
          <span className="stepper">
            <button type="button" className="button button-secondary" aria-label={t("fewer")} disabled={copies <= 1} onClick={() => setCopies((c) => Math.max(1, c - 1))}>
              −
            </button>
            <input
              id={ids.copies}
              type="number"
              className="input"
              min={1}
              max={20}
              value={copies}
              onChange={(e) => setCopies(Math.max(1, Math.min(20, Number(e.target.value) || 1)))}
            />
            <button type="button" className="button button-secondary" aria-label={t("more")} disabled={copies >= 20} onClick={() => setCopies((c) => Math.min(20, c + 1))}>
              +
            </button>
          </span>
        </div>
        <details className="print-reason" open={reasonOpen} onToggle={(e) => setShowReason((e.target as HTMLDetailsElement).open)}>
          <summary>{t("reprintQuestion")}</summary>
          <div className="field">
            <label htmlFor={ids.reason} className="field-label">
              {t("reason")}
              {reprintCodes.length ? <span aria-hidden="true"> *</span> : null}
            </label>
            <input
              id={ids.reason}
              ref={reasonRef}
              className="input"
              maxLength={200}
              minLength={reason ? 3 : undefined}
              required={reprintCodes.length > 0}
              value={reason}
              aria-describedby={`${ids.reason}-hint`}
              onChange={(e) => setReason(e.target.value)}
            />
            <p id={`${ids.reason}-hint`} className="field-hint">
              {t("reasonHint")}
            </p>
          </div>
        </details>
        <p className="print-summary" aria-live="polite">
          {t("summary", { codes: values.length, copies, total })}
        </p>
        <div aria-live="polite" className="live">
          {error ? (
            <div className="banner banner-danger" role="alert">
              <span>
                {message(error)}
                {reprintCodes.length ? <span className="code"> {reprintCodes.slice(0, 20).join(", ")}</span> : null}
                {unknown.length ? <span className="code"> {unknown.slice(0, 20).join(", ")}</span> : null}
              </span>
              {unknown.length ? (
                <button
                  type="button"
                  className="button button-secondary button-small"
                  onClick={() => {
                    const drop = new Set(unknown);
                    setText(values.filter((v) => !drop.has(v)).join("\n"));
                    setError(null);
                  }}
                >
                  {t("removeUnknown", { count: unknown.length })}
                </button>
              ) : null}
            </div>
          ) : null}
          {printed ? (
            <p className="banner banner-info" role="status">
              {t("printedOnce")}
            </p>
          ) : null}
        </div>
        <div className="form-actions print-actions">
          <button
            type="submit"
            className={`button ${batch ? "button-secondary" : "button-primary"}`}
            disabled={busy || values.length === 0 || values.length > MAX}
            aria-busy={busy || undefined}
          >
            {t("prepare")}
          </button>
          {batch ? (
            <button type="button" className="button button-primary" onClick={() => window.print()}>
              <Icon name="print" size={18} /> {t("print", { count: batch.labels.length * batch.copies })}
            </button>
          ) : null}
        </div>
      </section>
      </form>

      {batch && scheme === null ? <ErrorBanner error={new ApiError(0, "QR_SCHEME_UNKNOWN")} /> : null}
      {batch && scheme ? (
        <>
          <style>{`@media print { ${PAGE[batch.layout]} }`}</style>
          {batch.reprint ? <p className="banner banner-warning no-print">{t("reprintNotice")}</p> : null}
          <p className="field-hint no-print">{t("previewHint")}</p>
          <div className={`labels layout-${batch.layout}`} aria-label={t("preview")}>
            {batch.labels.flatMap((label) =>
              Array.from({ length: batch.copies }, (_, n) => (
                <div key={`${label.code}-${n}`} className="label">
                  <QrSvg value={payload(scheme, label.target, label.code)} label={label.code} />
                  <div className="label-text">
                    <p className="label-code">{label.code}</p>
                    <p className="label-title">{label.title}</p>
                    {label.subtitle ? <p className="label-meta">{label.subtitle}</p> : null}
                    <p className="label-meta">
                      {[
                        label.pack_code && label.pack_code !== label.code ? t("pack", { code: label.pack_code }) : null,
                        label.unit_index ? t("unit", { n: label.unit_index }) : null,
                        label.expiry_date ? t("expires", { date: dates.date(label.expiry_date) }) : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                  </div>
                </div>
              )),
            )}
          </div>
        </>
      ) : null}

      {history && history.length > 0 ? (
        <section className="settings-section no-print" aria-labelledby="prints-title">
          <h2 id="prints-title" className="section-title">
            {t("history", { code: firstCode ?? "" })}
          </h2>
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">{t("when")}</th>
                <th scope="col">{t("layout")}</th>
                <th scope="col">{t("copies")}</th>
                <th scope="col">{t("reason")}</th>
              </tr>
            </thead>
            <tbody>
              {history.map((p) => (
                <tr key={p.id}>
                  <td data-label={t("when")}>
                    {dates.dateTime(p.printed_at)}
                    {p.reprint ? <span className="badge badge-warning">{t("reprint")}</span> : null}
                  </td>
                  <td data-label={t("layout")}>{t(`layouts.${p.layout}` as never)}</td>
                  <td data-label={t("copies")}>{p.copies}</td>
                  <td data-label={t("reason")}>{p.reason ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}
    </div>
  );
}
