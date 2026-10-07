"use client";

import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Sku } from "../catalog/types";
import { Icon } from "../Icon";
import { IconButton } from "../IconButton";
import { Picker, skuOption, type Option } from "./ui";

export interface LineBase {
  key: string;
  sku: Option | null;
  /** the SKU's record (tracking mode, unit) once known */
  info: Sku | null;
  quantity: string;
}

export const newLine = <L extends LineBase>(extra: Omit<L, keyof LineBase>): L =>
  ({ key: crypto.randomUUID(), sku: null, info: null, quantity: "", ...extra }) as L;

interface Props<L extends LineBase> {
  lines: L[];
  /** applied to the latest lines: a SKU lookup that answers late must not undo edits made meanwhile */
  onChange: (update: (lines: L[]) => L[]) => void;
  blank: () => L;
  /** extra fields of one line (lot, expiry, QC status…) */
  extra?: (line: L, set: (patch: Partial<L>) => void) => React.ReactNode;
  /** shown next to the line number (e.g. what happens to the stock on posting) */
  head?: (line: L) => React.ReactNode;
  disabled?: boolean;
}

/** Lines of a draft document: a searchable SKU, a quantity in the SKU's unit, and per-document extras. */
export function LineEditor<L extends LineBase>({ lines, onChange, blank, extra, head, disabled }: Props<L>) {
  const t = useTranslations("ops.lines");
  const set = (key: string, patch: Partial<L>) =>
    onChange((current) => current.map((l) => (l.key === key ? { ...l, ...patch } : l)));

  return (
    <fieldset className="fieldset lines" disabled={disabled}>
      <legend className="section-title">
        {t("title")} <span className="count-pill">{lines.length}</span>
      </legend>
      {lines.length === 0 ? <p className="field-hint">{t("none")}</p> : null}
      <ol className="line-list">
        {lines.map((line, n) => (
          <li key={line.key} className="line-card">
            <div className="line-head">
              <span className="line-no">{t("lineNo", { n: n + 1 })}</span>
              {line.info ? <span className="cell-meta line-name">{line.info.name}</span> : null}
              {head?.(line)}
              <span className="line-remove">
                <IconButton icon="trash" label={t("removeLine", { n: n + 1 })} onClick={() => onChange((current) => current.filter((l) => l.key !== line.key))} />
              </span>
            </div>
            <SkuInfo line={line} onInfo={(info) => set(line.key, { info } as Partial<L>)} />
            <div className="line-fields">
            <Picker
              label={t("sku")}
              value={line.sku}
              required
              resource="catalog/v1/skus"
              toOption={skuOption}
              className="line-span-2"
              onChange={(sku) => set(line.key, { sku, info: null } as Partial<L>)}
            />
            <div className="field">
              <label htmlFor={`${line.key}-qty`} className="field-label">
                {t("quantity")}
                {line.info ? ` (${line.info.base_uom_code})` : null}
                <span aria-hidden="true"> *</span>
              </label>
              <input
                id={`${line.key}-qty`}
                className="input"
                inputMode="decimal"
                required
                pattern="\d{1,12}(\.\d{1,6})?"
                autoComplete="off"
                value={line.quantity}
                onChange={(e) => set(line.key, { quantity: e.target.value } as Partial<L>)}
              />
            </div>
            {extra?.(line, (patch) => set(line.key, patch))}
            </div>
          </li>
        ))}
      </ol>
      <button type="button" className="button button-secondary button-add" onClick={() => onChange((current) => [...current, blank()])}>
        <Icon name="plus" size={18} />
        {t("add")}
      </button>
    </fieldset>
  );
}

/** Fetches the chosen SKU's record once, for its tracking mode and unit. */
function SkuInfo<L extends LineBase>({ line, onInfo }: { line: L; onInfo: (info: Sku) => void }) {
  const [asked, setAsked] = useState<string | null>(null);
  const id = line.sku?.id ?? null;
  useEffect(() => {
    if (id === null || line.info?.id === id || asked === id) return;
    setAsked(id);
    api<Sku>(`catalog/v1/skus/${id}`)
      .then(onInfo)
      .catch(() => undefined);
  }, [id, line.info, asked, onInfo]);
  return null;
}
