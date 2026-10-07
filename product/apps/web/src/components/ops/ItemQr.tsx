"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { useEffect, useId, useRef } from "react";
import { useQrScheme } from "../catalog/SkuQr";
import { QrSvg } from "../print/QrSvg";
import { payload } from "../scan/parse";
import { useDates, useQty } from "./data";
import type { StockRow } from "./types";
import { Facts } from "./ui";

/** Which batch, pack or unit a stock row is: "Unit 3 of P-000001", "Pack P-000001", "Batch L-…". */
export function useIdentity() {
  const t = useTranslations("ops.inventory");
  return (s: StockRow) =>
    s.kind === "serial_item" && s.pack_code && s.unit_index
      ? t("unitOf", { n: s.unit_index, pack: s.pack_code })
      : s.kind === "expiry_group" && s.pack_code
        ? t("packOf", { pack: s.pack_code })
        : t("batchOf", { code: s.code });
}

/** The stock item's own QR code (``<scheme>item/<code>``, what labels carry and Scan resolves) and its details. */
export function ItemQrDialog({ item, canPrint, onClose }: { item: StockRow | null; canPrint: boolean; onClose: () => void }) {
  const t = useTranslations("ops.inventory");
  const tc = useTranslations("catalog.common");
  const scheme = useQrScheme();
  const identity = useIdentity();
  const dates = useDates();
  const qty = useQty();
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (item && !dialog.open) dialog.showModal();
    else if (!item && dialog.open) dialog.close();
  }, [item]);

  const value = item && scheme !== null ? payload(scheme, "item", item.code) : null;
  return (
    <dialog ref={ref} className="dialog" aria-labelledby={titleId} onClose={onClose}>
      <div className="dialog-head">
        <h2 id={titleId} className="dialog-title">
          {item ? t("qrTitle", { code: item.code }) : ""}
        </h2>
      </div>
      {item ? (
        <div className="dialog-body">
          {value ? (
            <figure className="sku-qr">
              <QrSvg value={value} label={t("qrTitle", { code: item.code })} />
              <figcaption>
                <span className="code sku-qr-code">{item.code}</span>
                <span>{identity(item)}</span>
                <span className="field-hint">{t("qrHint", { value })}</span>
                {canPrint ? (
                  <Link className="button button-secondary button-small" href={`/app/print?codes=${encodeURIComponent(item.code)}`}>
                    {t("printOne")}
                  </Link>
                ) : null}
              </figcaption>
            </figure>
          ) : (
            <p className="field-hint">{t("qrNoScheme")}</p>
          )}
          <Facts
            items={[
              [t("sku"), <span key="sku" className="code">{item.sku_code}</span>],
              [t("supplierBatch"), item.supplier_code ? <span key="sup" className="code">{item.supplier_code}</span> : "—"],
              [t("made"), dates.date(item.manufacture_date ?? null)],
              [t("expiry"), dates.date(item.expiry_date)],
              [t("receivedAt"), dates.date(item.received_at)],
              [t("place"), `${item.facility_code} / ${item.store_code}`],
              [t("quantity"), qty(item.quantity)],
              [t("qcStatus"), t(`qc.${item.qc_status}`)],
            ]}
          />
        </div>
      ) : null}
      <div className="dialog-actions">
        <button type="button" className="button button-secondary" onClick={onClose}>
          {tc("close")}
        </button>
      </div>
    </dialog>
  );
}
