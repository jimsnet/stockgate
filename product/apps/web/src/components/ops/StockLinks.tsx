"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { stockHref } from "./inventoryUrl";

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
