"use client";

import { useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useDates, useLoad, useOpsError } from "../ops/data";
import type { LabelBatch } from "../ops/types";
import { ErrorBanner } from "../ops/ui";
import { payload } from "../scan/parse";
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

export function PrintView({ initialCodes }: { initialCodes: string[] }) {
  const t = useTranslations("print");
  const message = useOpsError();
  const dates = useDates();
  const ids = { codes: useId(), layout: useId(), copies: useId(), reason: useId() };
  const reasonRef = useRef<HTMLInputElement>(null);
  const [text, setText] = useState(initialCodes.join("\n"));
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
