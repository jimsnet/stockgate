"use client";

import { useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import { api, ApiError, type Paged } from "@/lib/api";
import type { ParsedScan } from "../catalog/types";
import { Icon } from "../Icon";
import { useDates, useOpsError } from "./data";
import type { SupplierCodeRecord } from "./types";
import { TextField, type Option } from "./ui";

const REASONS = ["length", "pattern", "code", "date", "quantity", "gs1_format", "check_digit"];

export interface SupplierFields {
  supplier_code: string;
  supplier_raw: string;
  override_reason: string;
  /** set by the server when a supervisor saved the override */
  override_by: string | null;
}

/** What a scan of the supplier's label fills in on a receipt line. */
export interface ScanFill extends Partial<SupplierFields> {
  lot_code?: string;
  manufacture_date?: string;
  expiry_date?: string;
  quantity?: string;
}

interface SupplierMatch {
  id: string;
  code: string;
  name: string;
  parsed: ParsedScan;
}

interface Props {
  lineKey: string;
  fields: SupplierFields;
  supplierId: string | null;
  /** line number of an earlier line of this receipt with the same code */
  sameAs: number | null;
  canOverride: boolean;
  set: (patch: ScanFill) => void;
  /** sets the receipt's supplier when a scan made before choosing one identifies it */
  onSupplier: (supplier: Option) => void;
}

function fillFrom(parsed: ParsedScan, raw: string): ScanFill {
  const fill: ScanFill = { supplier_code: parsed.code, supplier_raw: raw, override_reason: "", override_by: null };
  if (parsed.lot) fill.lot_code = parsed.lot;
  if (parsed.production_date) fill.manufacture_date = parsed.production_date;
  if (parsed.expiry_date) fill.expiry_date = parsed.expiry_date;
  if (parsed.quantity) fill.quantity = parsed.quantity;
  return fill;
}

/**
 * The code on the supplier's label for one receipt line: scanned (and read with the supplier's label format) or
 * typed. A code received before needs a supervisor's reason, so the repeat is shown before saving.
 */
export function SupplierLabel({ lineKey, fields, supplierId, sameAs, canOverride, set, onSupplier }: Props) {
  const t = useTranslations("ops.inbound");
  const tr = useTranslations("catalog.suppliers.reasons");
  const message = useOpsError();
  const dates = useDates();
  const id = useId();
  const [scan, setScan] = useState("");
  const [reading, setReading] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [repeat, setRepeat] = useState<SupplierCodeRecord | null>(null);
  const [choices, setChoices] = useState<{ raw: string; matches: SupplierMatch[] } | null>(null);
  const code = fields.supplier_code.trim();

  useEffect(() => {
    setRepeat(null);
    if (!supplierId || !code) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api<Paged<SupplierCodeRecord>>("inventory/v1/supplier-codes", { query: { supplier_id: supplierId, code, limit: 1 }, signal: controller.signal })
        .then((page) => setRepeat(page.items[0] ?? null))
        .catch(() => undefined);
    }, 300);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [supplierId, code]);

  function choose(match: SupplierMatch, raw: string) {
    onSupplier({ id: match.id, label: match.code, meta: match.name });
    set(fillFrom(match.parsed, raw));
    setChoices(null);
    setScan("");
  }

  async function read() {
    const value = scan;
    if (!value) return;
    setReading(true);
    setProblem(null);
    setChoices(null);
    try {
      if (supplierId) {
        const parsed = await api<ParsedScan>(`catalog/v1/suppliers/${supplierId}/parse`, { method: "POST", body: { value } });
        set(fillFrom(parsed, value));
        setScan("");
        return;
      }
      const { items } = await api<{ items: SupplierMatch[] }>("catalog/v1/suppliers/identify", { method: "POST", body: { value } });
      const [only, ...more] = items;
      if (only && more.length === 0) choose(only, value);
      else if (only) setChoices({ raw: value, matches: items });
      else setProblem(t("noSupplierMatch"));
    } catch (error) {
      const reason = error instanceof ApiError && error.code === "QR_NOT_MATCHED" ? String(error.extras.reason ?? "") : "";
      setProblem(REASONS.includes(reason) ? tr(reason) : message(error));
    } finally {
      setReading(false);
    }
  }

  const received = repeat ? (repeat.pack_code ?? repeat.stock_item_code) : null;

  return (
    <>
      <div className="field line-span-4">
        <label htmlFor={`${lineKey}-scan`} className="field-label">
          {t("supplierScan")}
        </label>
        <div className="input-row">
          <input
            id={`${lineKey}-scan`}
            className="input input-code"
            value={scan}
            maxLength={512}
            autoComplete="off"
            spellCheck={false}
            aria-describedby={`${id}-scan-hint`}
            onChange={(e) => setScan(e.target.value)}
            onKeyDown={(e) => {
              // a scanner ends with Enter: read the label instead of saving the draft
              if (e.key === "Enter") {
                e.preventDefault();
                void read();
              }
            }}
          />
          <button type="button" className="button button-secondary" disabled={!scan || reading} aria-busy={reading || undefined} onClick={() => void read()}>
            {t("read")}
          </button>
        </div>
        <p id={`${id}-scan-hint`} className="field-hint">
          {supplierId ? t("supplierScanHint") : t("supplierFirst")}
        </p>
      </div>
      <TextField
        label={t("supplierCode")}
        value={fields.supplier_code}
        max={200}
        code
        className="line-span-2"
        onChange={(supplier_code) => set({ supplier_code, supplier_raw: "", override_reason: "", override_by: null })}
      />
      <div className="line-wide" aria-live="polite">
        {problem ? (
          <p className="banner banner-danger" role="alert">
            <Icon name="warning" size={20} />
            <span>{problem}</span>
          </p>
        ) : null}
        {choices && !supplierId ? (
          <div className="banner banner-info supplier-choices">
            <span>{t("pickSupplier")}</span>
            <div>
              {choices.matches.map((m) => (
                <button key={m.id} type="button" className="button button-secondary" onClick={() => choose(m, choices.raw)}>
                  <span className="code">{m.code}</span> {m.name}
                </button>
              ))}
            </div>
          </div>
        ) : null}
        {code && sameAs !== null ? (
          <p className="banner banner-warning">
            <Icon name="warning" size={20} />
            <span>{t("sameCodeAs", { line: sameAs })}</span>
          </p>
        ) : null}
        {repeat ? (
          <p className="banner banner-warning">
            <Icon name="warning" size={20} />
            <span>
              {t("repeat", { date: dates.dateTime(repeat.received_at), code: received ?? "" })}{" "}
              {fields.override_by ? t("repeatAllowed") : canOverride ? t("repeatReason") : t("repeatNeedsSupervisor")}
            </span>
          </p>
        ) : null}
      </div>
      {repeat || fields.override_reason ? (
        canOverride ? (
          <TextField
            label={t("overrideReason")}
            hint={t("overrideReasonHint")}
            value={fields.override_reason}
            max={500}
            wide
            onChange={(override_reason) => set({ override_reason })}
          />
        ) : fields.override_reason ? (
          <div className="field">
            <span className="field-label">{t("overrideReason")}</span>
            <span>{fields.override_reason}</span>
          </div>
        ) : null
      ) : null}
    </>
  );
}
