"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { useEffect, useId, useMemo, useState } from "react";
import type { Paged } from "@/lib/api";
import { useFacilityFilter } from "../FacilityScope";
import { IconButton } from "../IconButton";
import { rowOpen, useRowHref } from "../rowOpen";
import { StatusIcon } from "../StatusIcon";
import { NoMatches, TableHead, useTableQuery, type HeadColumn } from "../table/DataTable";
import { useDates, useLoad, usePlaces, useQty } from "./data";
import { stockHref, useInventoryUrl, type InventoryState } from "./inventoryUrl";
import { ItemQrDialog, useIdentity } from "./ItemQr";
import { CorrectButton, DocLink, SkuLink, TraceButton } from "./StockLinks";
import { Traceability } from "./Traceability";
import type { Balance, StockRow } from "./types";
import { Empty, ErrorBanner, facilityOption, Loading, Pager, Picker, skuOption, StoreSelect } from "./ui";

const PAGE = 50;
const NEAR_DAYS = 30;
const QC_STATES = ["passed", "pending", "failed"] as const;

type Filters = Pick<InventoryState, "facility" | "sku" | "store_id">;

export function InventoryView({ canPrint, canCorrect = false }: { canPrint: boolean; canCorrect?: boolean }) {
  const t = useTranslations("ops.inventory");
  const view = useInventoryUrl();
  const { tab, go } = view;
  const filters: Filters = { facility: view.facility, sku: view.sku, store_id: view.store_id };
  const setFilters = (apply: (f: Filters) => Filters) => go(apply(filters));
  const places = usePlaces();
  return (
    <>
      <div className="subnav" role="tablist" aria-label={t("views")}>
        <ul className="subnav-list">
          {(["balances", "stock", "trace"] as const).map((id) => (
            <li key={id}>
              <button
                type="button"
                role="tab"
                className="subnav-link"
                aria-selected={tab === id}
                onClick={() => (id !== tab ? go({ tab: id }, "push") : undefined)}
              >
                {t(id)}
              </button>
            </li>
          ))}
        </ul>
      </div>
      {tab === "trace" ? (
        <Traceability item={view.item} search={view.code} onSearch={(code) => go({ code })} onItem={(item) => go({ item }, "push")} />
      ) : (
        <>
      <div className="toolbar toolbar-wrap">
        <Picker
          label={t("facility")}
          value={filters.facility}
          resource="catalog/v1/facilities"
          toOption={facilityOption}
          onChange={(facility) => setFilters((f) => ({ ...f, facility }))}
        />
        <StoreSelect
          label={t("store")}
          value={filters.store_id}
          stores={places.stores}
          emptyLabel={t("allStores")}
          onChange={(store_id) => setFilters((f) => ({ ...f, store_id }))}
        />
        <Picker label={t("sku")} value={filters.sku} resource="catalog/v1/skus" toOption={skuOption} onChange={(sku) => setFilters((f) => ({ ...f, sku }))} />
        {filters.facility || filters.sku || filters.store_id ? (
          <button type="button" className="button button-secondary toolbar-clear" onClick={() => go({ facility: null, sku: null, store_id: "", code: "" })}>
            {t("clear")}
          </button>
        ) : null}
      </div>
      {tab === "balances" ? (
        <Balances filters={filters} />
      ) : (
        <Stock filters={filters} code={view.code} onCode={(code) => go({ code })} qc={view.qc} onQc={(qc) => go({ qc })} canPrint={canPrint} canCorrect={canCorrect} />
      )}
        </>
      )}
    </>
  );
}

/** A facility picked on this page narrows further than the top-bar choice. */
function common(f: Filters, scope: string[] | undefined) {
  return { facility_id: f.facility ? [f.facility.id] : scope, sku_id: f.sku?.id, store_id: f.store_id };
}

const batchesOf = (b: Balance) => ({
  sku: { id: b.sku_id, label: b.sku_code },
  facility: { id: b.facility_id, label: b.facility_code },
  store_id: b.store_id,
});

function Balances({ filters }: { filters: Filters }) {
  const t = useTranslations("ops.inventory");
  const qty = useQty();
  const scope = useFacilityFilter();
  const rowHref = useRowHref();
  const columns = useMemo<HeadColumn[]>(
    () => [
      { key: "sku", label: t("sku"), sort: true, filter: { kind: "text" } },
      { key: "place", label: t("place"), sort: true, filter: { kind: "text" } },
      ...(
        [
          ["on_hand", "onHand"],
          ["available", "available"],
          ["reserved", "reserved"],
          ["pending_qc", "pendingQc"],
          ["qc_failed", "failedQc"],
          ["expired", "expired"],
        ] as const
      ).map(([key, label]): HeadColumn => ({ key, label: t(label), sort: true, filter: { kind: "number" } })),
    ],
    [t],
  );
  const key = JSON.stringify(common(filters, scope));
  const table = useTableQuery({ columns, pageSize: PAGE, resetKey: key });
  const { data, error, reload } = useLoad<Paged<Balance>>("inventory/v1/balances", { ...common(filters, scope), ...table.params });
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  if (data.total === 0 && !table.filtered) return <Empty title={t("emptyTitle")} body={t("emptyBody")} />;
  return (
    <>
      <div className="table-scroll">
      <table className="data-table">
        <caption className="visually-hidden">{t("balances")}</caption>
        <TableHead columns={columns} query={table} />
        <tbody>
          {data.items.length === 0 ? <NoMatches span={columns.length} query={table} /> : null}
          {data.items.map((b) => {
            const batches = stockHref(batchesOf(b));
            return (
              <tr key={`${b.sku_id}-${b.facility_id}-${b.store_id}`} {...rowHref(batches)}>
                <td data-label={t("sku")}>
                  <Link href={batches} className="link code" aria-label={t("showBatches", { code: b.sku_code, place: `${b.facility_code} / ${b.store_code}` })}>
                    {b.sku_code}
                  </Link>
                  <span className="cell-meta">{b.sku_name}</span>
                </td>
                <td data-label={t("place")} className="code">
                  {b.facility_code} / {b.store_code}
                </td>
                <td data-label={t("onHand")}>
                  {qty(b.on_hand)} <span className="cell-meta">{b.uom_code}</span>
                </td>
                <td data-label={t("available")}>
                  <strong>{qty(b.available)}</strong>
                </td>
                <td data-label={t("reserved")}>{qty(b.reserved)}</td>
                <td data-label={t("pendingQc")}>{Number(b.pending_qc) > 0 ? <span className="badge badge-primary">{qty(b.pending_qc)}</span> : qty(b.pending_qc)}</td>
                <td data-label={t("failedQc")}>
                  {Number(b.qc_failed) > 0 ? (
                    <Link
                      href={stockHref({ ...batchesOf(b), qc: "failed" })}
                      className="link"
                      title={t("showRejected", { code: b.sku_code })}
                    >
                      {qty(b.qc_failed)}
                    </Link>
                  ) : (
                    qty(b.qc_failed)
                  )}
                </td>
                <td data-label={t("expired")}>{Number(b.expired) > 0 ? <span className="badge badge-danger">{qty(b.expired)}</span> : qty(b.expired)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      </div>
      <Pager total={data.total} offset={table.offset} size={table.size} onChange={table.setOffset} onSize={table.setSize} />
    </>
  );
}

function isoIn(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
}

function Stock({
  filters,
  code,
  onCode,
  qc,
  onQc,
  canPrint,
  canCorrect,
}: {
  filters: Filters;
  code: string;
  onCode: (code: string) => void;
  qc: InventoryState["qc"];
  onQc: (qc: InventoryState["qc"]) => void;
  canPrint: boolean;
  canCorrect: boolean;
}) {
  const t = useTranslations("ops.inventory");
  const qty = useQty();
  const dates = useDates();
  const scope = useFacilityFilter();
  const ids = { q: useId(), kind: useId(), near: useId() };
  const [q, setQ] = useState(code);
  const [kind, setKind] = useState("");
  const [near, setNear] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const columns = useMemo<HeadColumn[]>(
    () => [
      { key: "code", label: t("code"), sort: true },
      { key: "sku", label: t("sku"), sort: true, filter: { kind: "text" } },
      { key: "batch", label: t("batchUnit"), sort: true, filter: { kind: "text" } },
      { key: "place", label: t("place"), sort: true, filter: { kind: "text" } },
      { key: "source", label: t("source"), sort: true, filter: { kind: "text" } },
      {
        key: "qc",
        label: t("qcStatus"),
        sort: true,
        filter: { kind: "select", options: QC_STATES.map((s) => ({ value: s, label: t(`qc.${s}`) })) },
      },
      { key: "quantity", label: t("quantity"), sort: true, filter: { kind: "number" } },
      { key: "made", label: t("made"), sort: true, filter: { kind: "date" } },
      { key: "expiry", label: t("expiry"), sort: true, filter: { kind: "date" } },
      { key: "received", label: t("receivedAt"), sort: true, filter: { kind: "date" } },
    ],
    [t],
  );
  const key = JSON.stringify([common(filters, scope), code, kind, near]);
  const table = useTableQuery({ columns, initialFilters: qc ? { qc } : {}, pageSize: PAGE, resetKey: key });
  const { setFilter } = table;
  const typedQc = table.inputs.qc ?? "";
  useEffect(() => setFilter("qc", qc), [qc, setFilter]);
  useEffect(() => {
    if (typedQc !== qc) onQc(typedQc as InventoryState["qc"]);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- follow the column filter only
  }, [typedQc]);
  const [qrItem, setQrItem] = useState<StockRow | null>(null);
  const identity = useIdentity();

  useEffect(() => setQ((current) => (current.trim() === code ? current : code)), [code]);
  useEffect(() => {
    const typed = q.trim();
    if (typed === code) return;
    const timer = setTimeout(() => onCode(typed), 300);
    return () => clearTimeout(timer);
  }, [q, code, onCode]);
  const { data, error, reload } = useLoad<Paged<StockRow>>("inventory/v1/stock", {
    ...common(filters, scope),
    q: code,
    kind,
    expires_before: near ? isoIn(NEAR_DAYS) : null,
    ...table.params,
  });
  const soon = isoIn(NEAR_DAYS);

  const toggle = (c: string) =>
    setSelected((s) => {
      const next = new Set(s);
      if (next.has(c)) next.delete(c);
      else next.add(c);
      return next;
    });

  return (
    <>
      <div className="toolbar toolbar-wrap">
        <label className="field-inline toolbar-search" htmlFor={ids.q}>
          <span className="visually-hidden">{t("searchCode")}</span>
          <input id={ids.q} type="search" className="input" placeholder={t("searchCode")} value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <label className="field-inline" htmlFor={ids.kind}>
          <span className="visually-hidden">{t("kind")}</span>
          <select id={ids.kind} className="select" value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">{t("anyKind")}</option>
            <option value="lot">{t("kinds.lot")}</option>
            <option value="expiry_group">{t("kinds.expiry_group")}</option>
            <option value="serial_item">{t("kinds.serial_item")}</option>
          </select>
        </label>
        <div className="field-check field-check-inline">
          <input id={ids.near} type="checkbox" className="checkbox" checked={near} onChange={(e) => setNear(e.target.checked)} />
          <label htmlFor={ids.near}>{t("nearExpiry", { days: NEAR_DAYS })}</label>
        </div>
        <div className="toolbar-spacer" />
        {canPrint && selected.size > 0 ? (
          <Link href={`/app/print?codes=${encodeURIComponent([...selected].slice(0, 500).join(","))}`} className="button button-primary">
            {t("printSelected", { count: selected.size })}
          </Link>
        ) : null}
      </div>
      {error ? (
        <ErrorBanner error={error} onRetry={reload} />
      ) : !data ? (
        <Loading />
      ) : data.total === 0 && !table.filtered && !code && !kind && !near ? (
        <Empty title={t("emptyTitle")} body={t("emptyBody")} />
      ) : (
        <>
          <div className="table-scroll">
          <table className="data-table">
            <caption className="visually-hidden">{t("stock")}</caption>
            <TableHead columns={columns} query={table} lead={canPrint ? <span className="visually-hidden">{t("select")}</span> : undefined} />
            <tbody>
              {data.items.length === 0 ? <NoMatches span={columns.length + (canPrint ? 1 : 0)} query={table} /> : null}
              {data.items.map((s) => (
                <tr key={s.holding_id} {...rowOpen(() => setQrItem(s))}>
                  {canPrint ? (
                    <td data-label={t("select")}>
                      <input
                        type="checkbox"
                        className="checkbox"
                        aria-label={t("selectCode", { code: s.code })}
                        checked={selected.has(s.code)}
                        onChange={() => toggle(s.code)}
                      />
                    </td>
                  ) : null}
                  <td data-label={t("code")}>
                    <span className="sku-code-cell">
                      <Link href={`/app/scan?code=${encodeURIComponent(s.code)}`} className="link code">
                        {s.code}
                      </Link>
                      <IconButton icon="qr" label={t("showQr", { code: s.code })} onClick={() => setQrItem(s)} />
                      <TraceButton id={s.stock_item_id} code={s.code} />
                      {canCorrect ? <CorrectButton code={s.code} facilityId={s.facility_id} holdingId={s.holding_id} /> : null}
                    </span>
                    <span className="cell-meta">{t(`kinds.${s.kind}`)}</span>
                  </td>
                  <td data-label={t("sku")}>
                    <SkuLink id={s.sku_id} code={s.sku_code} />
                  </td>
                  <td data-label={t("batchUnit")} className="stock-batch">
                    {identity(s)}
                    {s.supplier_code ? <span className="cell-meta">{t("supplierBatchOf", { code: s.supplier_code })}</span> : null}
                  </td>
                  <td data-label={t("place")} className="code">
                    {s.facility_code} / {s.store_code}
                  </td>
                  <td data-label={t("source")}>
                    {s.source_type ? <DocLink type={s.source_type} id={s.source_id} number={s.source_number} /> : "—"}
                  </td>
                  <td data-label={t("qcStatus")}>
                    <StatusIcon status={s.qc_status} label={t(`qc.${s.qc_status}`)} />
                    {s.qc_document_id ? (
                      <span className="cell-meta">
                        <DocLink type="quality_inspection" id={s.qc_document_id} number={s.qc_number} />
                      </span>
                    ) : null}
                  </td>
                  <td data-label={t("quantity")}>
                    {qty(s.quantity)}
                    {Number(s.reserved) > 0 ? <span className="cell-meta">{t("reservedOf", { quantity: qty(s.reserved) })}</span> : null}
                  </td>
                  <td data-label={t("made")}>{dates.date(s.manufacture_date ?? null)}</td>
                  <td data-label={t("expiry")}>
                    {dates.date(s.expiry_date)}
                    {s.expired ? (
                      <span className="badge badge-danger">{t("expiredBadge")}</span>
                    ) : s.expiry_date && s.expiry_date < soon ? (
                      <span className="badge badge-warning">{t("soonBadge")}</span>
                    ) : null}
                  </td>
                  <td data-label={t("receivedAt")}>{dates.date(s.received_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
          <Pager total={data.total} offset={table.offset} size={table.size} onChange={table.setOffset} onSize={table.setSize} />
        </>
      )}
      <ItemQrDialog item={qrItem} canPrint={canPrint} onClose={() => setQrItem(null)} />
    </>
  );
}
