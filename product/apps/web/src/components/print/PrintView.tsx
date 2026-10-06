"use client";

import { useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useDates, useLoad, useOpsError } from "../ops/data";
import type { LabelBatch } from "../ops/types";
import { ErrorBanner } from "../ops/ui";
import { parseValue, payload } from "../scan/parse";
import { ScanInput } from "../scan/ScanInput";
import { QrSvg } from "./QrSvg";

const LAYOUTS = ["small", "medium", "large", "sheet"] as const;
type Layout = (typeof LAYOUTS)[number];
const MAX = 500;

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

  return (
    <div className="print">
      <section className="settings-section no-print print-add" aria-labelledby="print-add-title">
        <h2 id="print-add-title" className="section-title">
          {t("addTitle")}
        </h2>
        <ScanInput label={t("scanAdd")} hint={t("scanAddHint")} onScan={scanned} />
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
        <fieldset className="print-series">
          <legend className="field-label">{t("seriesTitle")}</legend>
          <div className="form-grid">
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
        <div aria-live="polite" className="live">
          {addNote ? (
            <p className={`banner banner-${addNote.tone}`} role="status">
              {addNote.text}
            </p>
          ) : null}
        </div>
      </section>
      <form className="settings-section no-print" onSubmit={(e) => void prepare(e)}>
        <div className="field">
          <label htmlFor={ids.codes} className="field-label">
            {t("codes")}
            <span aria-hidden="true"> *</span>
          </label>
          <textarea
            id={ids.codes}
            className="input input-code"
            rows={5}
            required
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
        <div className="form-grid">
          <div className="field">
            <label htmlFor={ids.layout} className="field-label">
              {t("layout")}
            </label>
            <select id={ids.layout} className="select" value={layout} onChange={(e) => setLayout(e.target.value as Layout)}>
              {LAYOUTS.map((l) => (
                <option key={l} value={l}>
                  {t(`layouts.${l}`)}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.copies} className="field-label">
              {t("copies")}
            </label>
            <input
              id={ids.copies}
              type="number"
              className="input"
              min={1}
              max={20}
              value={copies}
              onChange={(e) => setCopies(Math.max(1, Math.min(20, Number(e.target.value) || 1)))}
            />
          </div>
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
        </div>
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
        <div className="form-actions">
          <button type="submit" className="button button-primary" disabled={busy || values.length === 0 || values.length > MAX} aria-busy={busy || undefined}>
            {t("prepare")}
          </button>
          {batch ? (
            <button type="button" className="button button-primary" onClick={() => window.print()}>
              {t("print", { count: batch.labels.length * batch.copies })}
            </button>
          ) : null}
        </div>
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
