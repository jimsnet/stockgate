"use client";

import { useTranslations } from "next-intl";
import { useId } from "react";
import { editableQty, useLoad, useQty } from "./data";
import type { OpenOrder } from "./types";

const OPEN = "workflow/v1/purchase-orders/open";

/** The supplier's orders that can still be received; picking one offers its open lines. */
export function useOpenOrders(supplierId: string | null): OpenOrder[] {
  const { data } = useLoad<OpenOrder[]>(supplierId ? OPEN : null, { supplier_id: supplierId });
  return Array.isArray(data) ? data : [];
}

export interface OpenLineChoice {
  sku_id: string;
  sku_code: string;
  quantity: string;
  po_line_id: string;
}

export function PoPicker({
  orders,
  value,
  onChange,
  onAddLines,
  disabled,
}: {
  orders: OpenOrder[];
  value: string;
  onChange: (orderId: string) => void;
  onAddLines: (lines: OpenLineChoice[]) => void;
  disabled?: boolean;
}) {
  const t = useTranslations("ops.inbound");
  const qty = useQty();
  const id = useId();
  const chosen = orders.find((o) => o.id === value) ?? null;
  const open = (chosen?.lines ?? []).filter((l) => Number(l.open) > 0);
  return (
    <div className="field span-2">
      <label htmlFor={id} className="field-label">
        {t("purchaseOrder")}
      </label>
      <div className="field-inline">
        <select id={id} className="select" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} aria-describedby={`${id}-hint`}>
          <option value="">{t("noPurchaseOrder")}</option>
          {orders.map((o) => (
            <option key={o.id} value={o.id}>
              {o.number}
            </option>
          ))}
        </select>
        {chosen && open.length > 0 ? (
          <button
            type="button"
            className="button button-secondary"
            onClick={() => onAddLines(open.map((l) => ({ sku_id: l.sku_id, sku_code: l.sku_code, quantity: editableQty(l.open), po_line_id: l.id })))}
          >
            {t("addOpenLines", { count: open.length })}
          </button>
        ) : null}
      </div>
      <p id={`${id}-hint`} className="field-hint">
        {chosen
          ? t("openLinesHint", {
              lines: open.map((l) => `${l.sku_code} ${qty(l.open)}`).join(", ") || "—",
              tolerance: chosen.over_receipt_tolerance_pct.replace(/\.?0+$/, ""),
            })
          : t("purchaseOrderHint")}
      </p>
    </div>
  );
}

/** Which order line a receipt line delivers (lines of the same SKU only). */
export function PoLineSelect({
  order,
  skuId,
  value,
  onChange,
  lineKey,
}: {
  order: OpenOrder | null;
  skuId: string | null;
  value: string;
  onChange: (poLineId: string) => void;
  lineKey: string;
}) {
  const t = useTranslations("ops.inbound");
  const qty = useQty();
  if (!order) return null;
  const candidates = order.lines.filter((l) => l.sku_id === skuId);
  return (
    <div className="field">
      <label htmlFor={`${lineKey}-po`} className="field-label">
        {t("orderLine")}
      </label>
      <select id={`${lineKey}-po`} className="select" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{t("noOrderLine")}</option>
        {candidates.map((l) => (
          <option key={l.id} value={l.id}>
            {t("orderLineOption", { n: l.line_no, open: qty(l.open) })}
          </option>
        ))}
      </select>
    </div>
  );
}
