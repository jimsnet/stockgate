"use client";

import { useTranslations } from "next-intl";
import { useMemo, useState } from "react";
import type { Paged } from "@/lib/api";
import { useLoad, useQty } from "./data";
import { useIdentity } from "./ItemQr";
import { DocLink, SkuLink, TraceLink } from "./StockLinks";
import type { Inspection, InspectionLine, StockItemHit } from "./types";
import { ErrorBanner, Loading, Pager } from "./ui";

const PAGE = 50;

/** Every code a receipt (or production) brought in: what it is, how much, its QC outcome and what is left. */
export function ReceivedStock({ documentId, inspectionId }: { documentId: string; inspectionId: string | null | undefined }) {
  const t = useTranslations("ops.inbound");
  const tc = useTranslations("ops.cols");
  const tq = useTranslations("ops.qc");
  const qty = useQty();
  const identity = useIdentity();
  const [offset, setOffset] = useState(0);
  const { data: page, error } = useLoad<Paged<StockItemHit>>("inventory/v1/stock-items", { document_id: documentId, limit: PAGE, offset });
  const { data: inspection } = useLoad<Inspection>(inspectionId ? `workflow/v1/inspections/${inspectionId}` : null);
  const ids = useMemo(() => (page?.items ?? []).map((i) => i.stock_item_id), [page]);
  const { data: checked } = useLoad<Paged<InspectionLine>>(
    inspectionId && ids.length > 0 ? `workflow/v1/inspections/${inspectionId}/lines` : null,
    { stock_item_id: ids, limit: 200 },
  );
  const lines = useMemo(() => {
    const byItem = new Map<string, InspectionLine[]>();
    for (const line of checked?.items ?? []) byItem.set(line.stock_item_id, [...(byItem.get(line.stock_item_id) ?? []), line]);
    return byItem;
  }, [checked]);

  if (error) return <ErrorBanner error={error} />;
  if (page === null) return <Loading />;
  const qcLink = inspectionId ? <DocLink type="quality_inspection" id={inspectionId} number={inspection?.number} /> : null;

  function outcome(item: StockItemHit) {
    const found = lines.get(item.stock_item_id);
    if (!inspectionId || (checked && !found)) return <span className="cell-meta">{t("noInspection")}</span>;
    if (!found) return null;
    if (found.some((l) => l.passed_quantity === null)) {
      return (
        <span>
          <span className="badge badge-warning">{t("awaitingQc")}</span> {qcLink}
        </span>
      );
    }
    const passed = found.reduce((n, l) => n + Number(l.passed_quantity), 0);
    const failed = found.reduce((n, l) => n + Number(l.failed_quantity), 0);
    const reasons = [...new Set(found.map((l) => l.reason_code).filter((r): r is string => r !== null))];
    return (
      <span className="qc-outcome">
        {passed > 0 ? <span className="badge badge-ok">{t("released", { qty: qty(passed) })}</span> : null}
        {failed > 0 ? (
          <span className="badge badge-danger">
            {t("rejected", { qty: qty(failed) })}
            {reasons.length > 0 ? ` · ${reasons.map((r) => tq(`reasons.${r}` as never)).join(", ")}` : ""}
          </span>
        ) : null}{" "}
        {qcLink}
      </span>
    );
  }

  return (
    <>
      <table className="data-table">
        <thead>
          <tr>
            <th scope="col">{tc("code")}</th>
            <th scope="col">{tc("sku")}</th>
            <th scope="col">{t("receivedQty")}</th>
            <th scope="col">{t("quality")}</th>
            <th scope="col">{t("onHandNow")}</th>
          </tr>
        </thead>
        <tbody>
          {page.items.map((item) => (
            <tr key={item.stock_item_id}>
              <td data-label={tc("code")}>
                <TraceLink id={item.stock_item_id} code={item.code} />
                <span className="cell-meta">{identity(item)}</span>
              </td>
              <td data-label={tc("sku")}>
                <SkuLink id={item.sku_id} code={item.sku_code} />
                <span className="cell-meta">{item.sku_name}</span>
              </td>
              <td data-label={t("receivedQty")}>
                {qty(item.received)} {item.uom_code}
              </td>
              <td data-label={t("quality")}>{outcome(item)}</td>
              <td data-label={t("onHandNow")}>
                {qty(item.on_hand)} {item.uom_code}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <Pager total={page.total} offset={offset} size={PAGE} onChange={setOffset} />
    </>
  );
}
