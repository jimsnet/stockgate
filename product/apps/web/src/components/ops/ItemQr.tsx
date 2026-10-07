"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { useEffect, useId, useRef } from "react";
import { useQrScheme } from "../catalog/SkuQr";
import { QrSvg } from "../print/QrSvg";
import { payload } from "../scan/parse";
import { useDates, useQty } from "./data";
import { stockHref, traceHref } from "./inventoryUrl";
import { DocLink } from "./StockLinks";
import type { StockRow } from "./types";
import { Facts } from "./ui";

type Identified = Pick<StockRow, "kind" | "code" | "pack_code" | "unit_index">;

/** What a stock code stands for: "Unit 3 of pack PK-000001", "Expiry group G1 of pack PK-000001", "Batch …". */
export function useIdentity() {
  const t = useTranslations("ops.inventory");
  return (s: Identified) => {
    if (s.kind === "serial_item" && s.pack_code && s.unit_index) return t("unitOf", { n: s.unit_index, pack: s.pack_code });
    if (s.kind === "expiry_group" && s.pack_code) {
      const part = s.code.startsWith(`${s.pack_code}-`) ? s.code.slice(s.pack_code.length + 1) : s.code;
      return t("groupOf", { part, pack: s.pack_code });
    }
    return t("batchOf", { code: s.code });
  };
}

/** A stock item's details and its own QR code (``<scheme>item/<code>``, what labels carry and Scan resolves). */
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
          {item ? t("itemTitle", { code: item.code }) : ""}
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
              [
                t("sku"),
                <Link key="sku" className="link code" href={stockHref({ sku: { id: item.sku_id, label: item.sku_code } })} onClick={onClose} title={t("allBatchesOf", { code: item.sku_code })}>
                  {item.sku_code}
                </Link>,
              ],
              ...(item.pack_code && item.pack_code !== item.code
                ? ([
                    [
                      t("pack"),
                      <Link key="pack" className="link code" href={stockHref({ code: item.pack_code })} onClick={onClose} title={t("allOfPack", { pack: item.pack_code })}>
                        {item.pack_code}
                      </Link>,
                    ],
                  ] as [string, React.ReactNode][])
                : []),
              [t("supplierBatch"), item.supplier_code ? <span key="sup" className="code">{item.supplier_code}</span> : "—"],
              [t("made"), dates.date(item.manufacture_date ?? null)],
              [t("expiry"), dates.date(item.expiry_date)],
              [t("receivedAt"), dates.date(item.received_at)],
              [t("source"), item.source_type ? <DocLink key="src" type={item.source_type} id={item.source_id} number={item.source_number} /> : "—"],
              [t("place"), `${item.facility_code} / ${item.store_code}`],
              [t("quantity"), qty(item.quantity)],
              [
                t("qcStatus"),
                <span key="qc">
                  {t(`qc.${item.qc_status}`)}
                  {item.qc_document_id ? (
                    <>
                      {" · "}
                      <DocLink type="quality_inspection" id={item.qc_document_id} number={item.qc_number} />
                    </>
                  ) : null}
                </span>,
              ],
            ]}
          />
          <p>
            <Link className="button button-secondary button-small" href={traceHref(item.stock_item_id, item.code)} onClick={onClose}>
              {t("traceOf", { code: item.code })}
            </Link>
          </p>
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
