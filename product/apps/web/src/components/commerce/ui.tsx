"use client";

import { useFormatter, useTranslations } from "next-intl";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { api } from "@/lib/api";
import { useDates } from "../ops/data";
import type { HistoryEntry, TaxPart } from "./types";

/** Actors that are not people: approval below the limit, events from the warehouse, the e-invoice consumer. */
const SYSTEM_ACTORS: Record<string, string> = { "system:threshold": "threshold", workflow: "workflow", einvoice: "einvoice" };

// Documents record user ids; names are looked up once per id and shared by every <Person> on the page.
const names = new Map<string, Promise<string | null>>();
let batch: { ids: Set<string>; done: Promise<Record<string, string>> } | null = null;

function nameOf(id: string): Promise<string | null> {
  let found = names.get(id);
  if (found) return found;
  if (!batch) {
    const ids = new Set<string>();
    const done = Promise.resolve().then(() => {
      batch = null;
      return api<Record<string, string>>("commerce/v1/people", { query: { id: [...ids] } }).catch(() => ({}));
    });
    batch = { ids, done };
  }
  batch.ids.add(id);
  found = batch.done.then((all) => {
    if (typeof all[id] === "string") return all[id];
    names.delete(id);
    return null;
  });
  names.set(id, found);
  return found;
}

/** A user's name in place of the id a document recorded (the id while unknown). */
export function Person({ id }: { id: string | null | undefined }) {
  const t = useTranslations("commerce.doc.actors");
  const system = id ? SYSTEM_ACTORS[id] : undefined;
  const [name, setName] = useState<string | null>(null);
  useEffect(() => {
    if (!id || system) return;
    let live = true;
    void nameOf(id).then((n) => live && setName(n));
    return () => {
      live = false;
    };
  }, [id, system]);
  if (!id) return <>—</>;
  if (system) return <>{t(system as never)}</>;
  return name ? <span title={id}>{name}</span> : <span className="code">{id.length > 12 ? `${id.slice(0, 8)}…` : id}</span>;
}

/** Amounts arrive as decimal strings; shown in the document's currency and the user's locale. */
export function useMoney() {
  const format = useFormatter();
  return useCallback(
    (value: string | number | null | undefined, currency: string) => {
      if (value === null || value === undefined || value === "") return "—";
      try {
        return format.number(Number(value), { style: "currency", currency });
      } catch {
        return `${format.number(Number(value), { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${currency}`;
      }
    },
    [format],
  );
}

/** A button opening a dialog that asks for a reason (reject, cancel, short-close…). */
export function ReasonButton({
  label,
  title,
  fieldLabel,
  danger,
  busy,
  disabled,
  onSubmit,
}: {
  label: string;
  title: string;
  fieldLabel: string;
  danger?: boolean;
  busy?: boolean;
  disabled?: boolean;
  onSubmit: (reason: string) => Promise<unknown>;
}) {
  const tc = useTranslations("catalog.common");
  const ref = useRef<HTMLDialogElement>(null);
  const ids = { title: useId(), reason: useId() };
  const [reason, setReason] = useState("");
  return (
    <>
      <button
        type="button"
        className="button button-secondary"
        disabled={busy || disabled}
        aria-busy={busy || undefined}
        onClick={() => ref.current?.showModal()}
      >
        {label}
      </button>
      <dialog ref={ref} className="dialog" aria-labelledby={ids.title}>
        <form
          className="dialog-form"
          onSubmit={(e) => {
            e.preventDefault();
            ref.current?.close();
            void onSubmit(reason.trim()).then((done) => (done ? setReason("") : undefined));
          }}
        >
          <div className="dialog-head">
            <h2 id={ids.title} className="dialog-title">
              {title}
            </h2>
          </div>
          <div className="dialog-body">
            <div className="field">
              <label htmlFor={ids.reason} className="field-label">
                {fieldLabel}
                <span aria-hidden="true"> *</span>
              </label>
              <textarea
                id={ids.reason}
                className="input"
                rows={3}
                maxLength={500}
                required
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </div>
          </div>
          <div className="dialog-actions">
            <button type="button" className="button button-secondary" onClick={() => ref.current?.close()}>
              {tc("cancel")}
            </button>
            <button type="submit" className={`button ${danger ? "button-danger" : "button-primary"}`} disabled={!reason.trim()}>
              {label}
            </button>
          </div>
        </form>
      </dialog>
    </>
  );
}

/** Who moved the document to which status, when and why. */
export function HistoryList({ history }: { history: HistoryEntry[] }) {
  const t = useTranslations("commerce.doc");
  const ts = useTranslations("ops.status");
  const dates = useDates();
  const id = useId();
  if (history.length === 0) return null;
  return (
    <section aria-labelledby={id} className="doc-history">
      <h3 id={id} className="section-title">
        {t("history")}
      </h3>
      <ol className="history-list">
        {history.map((h, n) => (
          <li key={n}>
            <span className="cell-meta">{dates.dateTime(h.at)}</span>{" "}
            <strong>{t.has(`actions.${h.action}` as never) ? t(`actions.${h.action}` as never) : h.action}</strong>
            {" → "}
            {ts.has(h.to_status as never) ? ts(h.to_status as never) : h.to_status}
            <span className="cell-meta">
              {" · "}
              <Person id={h.actor} />
            </span>
            {h.note ? <p className="history-note">{h.note}</p> : null}
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Subtotal, tax per component and rate, and total. */
export function Totals({
  subtotal,
  taxes,
  taxTotal,
  total,
  currency,
}: {
  subtotal: string;
  taxes: TaxPart[];
  taxTotal: string;
  total: string;
  currency: string;
}) {
  const t = useTranslations("commerce.doc");
  const money = useMoney();
  return (
    <table className="data-table data-table-compact totals-table">
      <caption className="visually-hidden">{t("totals")}</caption>
      <tbody>
        <tr>
          <th scope="row">{t("subtotal")}</th>
          <td className="num">{money(subtotal, currency)}</td>
        </tr>
        {taxes.map((p) => (
          <tr key={`${p.code}-${p.rate}`}>
            <th scope="row">
              {p.name} {p.rate} %
            </th>
            <td className="num">{money(p.amount, currency)}</td>
          </tr>
        ))}
        {taxes.length === 0 ? (
          <tr>
            <th scope="row">{t("tax")}</th>
            <td className="num">{money(taxTotal, currency)}</td>
          </tr>
        ) : null}
        <tr className="totals-grand">
          <th scope="row">{t("total")}</th>
          <td className="num">{money(total, currency)}</td>
        </tr>
      </tbody>
    </table>
  );
}

/** Compact fields of a document line (price, category, date) next to the SKU and quantity. */
export function LineInput({ label, value, onChange, required, invalid, placeholder }: { label: string; value: string; onChange: (v: string) => void; required?: boolean; invalid?: boolean; placeholder?: string }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id} className="field-label">
        {label}
        {required ? <span aria-hidden="true"> *</span> : null}
      </label>
      <input
        id={id}
        className="input input-qty"
        inputMode="decimal"
        autoComplete="off"
        required={required}
        placeholder={placeholder}
        aria-invalid={invalid || undefined}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </div>
  );
}

export function LineSelect({ label, value, onChange, options, emptyLabel }: { label: string; value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; emptyLabel?: string }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id} className="field-label">
        {label}
      </label>
      <select id={id} className="select" value={value} onChange={(e) => onChange(e.target.value)}>
        {emptyLabel !== undefined ? <option value="">{emptyLabel}</option> : null}
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}

export function LineDate({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id} className="field-label">
        {label}
      </label>
      <input id={id} type="date" className="input" value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

/** "Rejected: wrong supplier" note on top of a document. */
export function ReviewNote({ note }: { note: string }) {
  const t = useTranslations("commerce.doc");
  return (
    <p className="banner banner-warning" role="note">
      <strong>{t("reviewNote")}</strong> {note}
    </p>
  );
}
