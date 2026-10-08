"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { IconButton } from "../IconButton";
import { stockHref, traceHref } from "./inventoryUrl";

/** A product code that opens the product's batches and units in Inventory. */
export function SkuLink({ id, code }: { id: string; code: string }) {
  const t = useTranslations("ops.inventory");
  return (
    <Link href={stockHref({ sku: { id, label: code } })} className="link code" title={t("allBatchesOf", { code })}>
      {code}
    </Link>
  );
}

/** A lot, pack or unit code that opens what Scan knows about it (the same as scanning its label). */
export function StockCodeLink({ code }: { code: string }) {
  const t = useTranslations("ops.inventory");
  return (
    <Link href={`/app/scan?code=${encodeURIComponent(code)}`} className="link code" title={t("openItem", { code })}>
      {code}
    </Link>
  );
}

/** A batch code that opens its traceability (where it came from, what it went into). */
export function TraceLink({ id, code }: { id: string; code: string }) {
  const t = useTranslations("ops.inventory");
  return (
    <Link href={traceHref(id, code)} className="link code" title={t("traceOf", { code })}>
      {code}
    </Link>
  );
}

export function TraceButton({ id, code }: { id: string; code: string }) {
  const t = useTranslations("ops.inventory");
  const router = useRouter();
  return <IconButton icon="trace" label={t("traceOf", { code })} onClick={() => router.push(traceHref(id, code))} />;
}

/** Start a stock correction for one stock position (its facility, found by its code). */
export function CorrectButton({ code, facilityId, holdingId }: { code: string; facilityId: string; holdingId: string }) {
  const t = useTranslations("ops.inventory");
  const router = useRouter();
  const query = new URLSearchParams({ facility: facilityId, code, holding: holdingId });
  return <IconButton icon="correction" label={t("correctOf", { code })} onClick={() => router.push(`/app/corrections/new?${query}`)} />;
}

const DOC_PAGES: Record<string, string> = {
  inbound_receipt: "/app/inbound",
  quality_inspection: "/app/qc",
  stock_issue: "/app/consumption",
  transfer: "/app/transfers",
  stock_correction: "/app/corrections",
};

/** A receipt, inspection, issue or transfer by its number, opening the document. */
export function DocLink({ type, id, number }: { type: string | null | undefined; id: string | null | undefined; number: string | null | undefined }) {
  const t = useTranslations("ops.inventory");
  const label = number || (type ? t(`docTypes.${DOC_PAGES[type] ? type : "other"}`) : "—");
  const page = type ? DOC_PAGES[type] : undefined;
  if (!page || !id) return <span className="code doc-number">{label}</span>;
  return (
    <Link href={`${page}/${id}`} className="link code doc-number" title={t("openDocument", { number: label })}>
      {label}
    </Link>
  );
}
