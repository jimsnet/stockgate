"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { useEffect, useId, useRef } from "react";
import { Icon } from "../Icon";
import { useLoad } from "../ops/data";
import { QrSvg } from "../print/QrSvg";
import { payload } from "../scan/parse";
import { SKU_PATTERN } from "./types";

const SKU_RE = new RegExp(`^${SKU_PATTERN}$`);

/** The tenant's QR scheme (e.g. ``wms://``); null while loading or when the tenant has none. */
export function useQrScheme(): string | null {
  const { data } = useLoad<{ qr_uri_scheme: string | null }>("platform/v1/tenants/me");
  return data?.qr_uri_scheme ?? null;
}

/** The product's QR code (``<scheme>sku/<code>``, what svc-qr resolves to the product) with a link to print it. */
export function SkuQrPreview({ scheme, code, name }: { scheme: string | null; code: string; name?: string }) {
  const t = useTranslations("catalog.items");
  const sku = code.trim().toUpperCase();
  if (!SKU_RE.test(sku)) return <p className="field-hint sku-qr-empty">{t("qrEmpty")}</p>;
  if (scheme === null) return <p className="field-hint sku-qr-empty">{t("qrNoScheme")}</p>;
  const value = payload(scheme, "sku", sku);
  return (
    <figure className="sku-qr">
      <QrSvg value={value} label={t("qrTitle", { code: sku })} />
      <figcaption>
        <span className="code sku-qr-code">{sku}</span>
        {name ? <span>{name}</span> : null}
        <span className="field-hint">{t("qrHint", { value })}</span>
        <Link className="button button-secondary button-small" href={`/app/print?codes=${encodeURIComponent(value)}`}>
          {t("qrPrint")}
        </Link>
      </figcaption>
    </figure>
  );
}

export function SkuQrButton({ code, onClick }: { code: string; onClick: () => void }) {
  const t = useTranslations("catalog.items");
  return (
    <button type="button" className="button button-secondary button-small button-icon" aria-label={t("showQr", { code })} title={t("showQr", { code })} onClick={onClick}>
      <Icon name="qr" size={18} />
    </button>
  );
}

export function SkuQrDialog({ sku, scheme, onClose }: { sku: { sku_code: string; name: string } | null; scheme: string | null; onClose: () => void }) {
  const t = useTranslations("catalog.items");
  const common = useTranslations("catalog.common");
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (sku && !dialog.open) dialog.showModal();
    else if (!sku && dialog.open) dialog.close();
  }, [sku]);

  return (
    <dialog ref={ref} className="dialog" aria-labelledby={titleId} onClose={onClose}>
      <div className="dialog-head">
        <h2 id={titleId} className="dialog-title">
          {sku ? t("qrTitle", { code: sku.sku_code }) : ""}
        </h2>
      </div>
      <div className="dialog-body">{sku ? <SkuQrPreview scheme={scheme} code={sku.sku_code} name={sku.name} /> : null}</div>
      <div className="dialog-actions">
        <button type="button" className="button button-secondary" onClick={onClose}>
          {common("close")}
        </button>
      </div>
    </dialog>
  );
}
