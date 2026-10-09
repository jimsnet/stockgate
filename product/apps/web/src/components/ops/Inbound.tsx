"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import type { Sku } from "../catalog/types";
import { editableQty, useAction, useDates, useDocument, usePlaces, useQty } from "./data";
import { DocFrame } from "./DocFrame";
import { DocList } from "./DocList";
import { ExpirySplit, expirySplit, newGroup, splitBody, type ExpiryFields } from "./ExpirySplit";
import { SkuLink } from "./StockLinks";
import { LineEditor, newLine, type LineBase } from "./LineEditor";
import { PoLineSelect, PoPicker, useOpenOrders } from "./PoReceiving";
import { ReceiptScan } from "./ReceiptScan";
import { ReceivedStock } from "./ReceivedStock";
import { SupplierLabel, type SupplierFields } from "./SupplierLabel";
import type { Receipt } from "./types";
import { ActedBy, ConfirmButton, ErrorBanner, StatusCell, Facts, facilityOption, Loading, Person, Picker, StoreSelect, supplierOption, TextField, type Option } from "./ui";

const BASE = "workflow/v1/receipts";

export function ReceiptsList({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("ops.inbound");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  return (
    <DocList<Receipt>
      resource={BASE}
      label={t("list")}
      statuses={["draft", "posting", "posted", "cancelled"]}
      searchLabel={t("search")}
      empty={{ title: t("emptyTitle"), body: t("emptyBody") }}
      create={canWrite ? { href: "/app/inbound/new", label: t("new") } : undefined}
      href={(r) => `/app/inbound/${r.id}`}
      number={(r) => r.number}
      columns={[
        { key: "number", label: tc("number"), render: (r) => r.number },
        { key: "status", label: tc("status"), render: (r) => <StatusCell status={r.status} /> },
        { key: "facility", label: tc("facility"), render: (r) => <span className="code">{r.facility_code}</span> },
        { key: "supplier", label: t("supplier"), render: (r) => (r.supplier_code ? <span className="code">{r.supplier_code}</span> : "—") },
        { key: "po", label: t("purchaseOrder"), render: (r) => (r.purchase_order_number ? <span className="code">{r.purchase_order_number}</span> : "—") },
        { key: "ref", label: t("sourceRef"), render: (r) => r.source_ref ?? "—" },
        { key: "lines", label: tc("lines"), render: (r) => r.line_count, filter: { kind: "number" } },
        { key: "created", label: tc("created"), render: (r) => dates.dateTime(r.created_at), filter: { kind: "date" } },
      ]}
    />
  );
}
interface Line extends LineBase, SupplierFields, ExpiryFields {
  lot_code: string;
  block_size: string;
  po_line_id: string;
}

const blankLine = () =>
  newLine<Line>({
    po_line_id: "",
    lot_code: "",
    manufacture_date: "",
    expiry_date: "",
    block_size: "",
    groups: [],
    unit_expiry: [],
    supplier_code: "",
    supplier_raw: "",
    override_reason: "",
    override_by: null,
  });

interface Draft {
  facility: Option | null;
  supplier: Option | null;
  purchase_order_id: string;
  store_id: string;
  source_ref: string;
  notes: string;
  lines: Line[];
}

function toDraft(r: Receipt): Draft {
  return {
    facility: { id: r.facility_id, label: r.facility_code },
    supplier: r.supplier_id ? { id: r.supplier_id, label: r.supplier_code ?? "", meta: r.supplier_name ?? undefined } : null,
    purchase_order_id: r.purchase_order_id ?? "",
    store_id: r.store_id ?? "",
    source_ref: r.source_ref ?? "",
    notes: r.notes ?? "",
    lines: (r.lines ?? []).map((l) => ({
      key: `${l.line_no}`,
      sku: { id: l.sku_id, label: l.sku_code },
      info: null,
      quantity: editableQty(l.quantity),
      po_line_id: l.po_line_id ?? "",
      lot_code: l.lot_code ?? "",
      manufacture_date: l.manufacture_date ?? "",
      expiry_date: l.expiry_date ?? "",
      block_size: l.block_size ? String(l.block_size) : "",
      groups: (l.groups ?? []).map((g) => newGroup(editableQty(g.quantity), g.expiry_date ?? "")),
      unit_expiry: (l.unit_expiry ?? []).map((d) => d ?? ""),
      supplier_code: l.supplier_code ?? "",
      supplier_raw: l.supplier_raw ?? "",
      override_reason: l.override_reason ?? "",
      override_by: l.override_by,
    })),
  };
}

/** `d` with the item records already fetched for `from`'s lines: what is sent depends on the tracking mode. */
function withInfo(d: Draft, from: Draft): Draft {
  return { ...d, lines: d.lines.map((l) => ({ ...l, info: l.info ?? from.lines.find((f) => f.key === l.key && f.sku?.id === l.sku?.id)?.info ?? null })) };
}

function toBody(d: Draft) {
  return {
    facility_id: d.facility?.id,
    supplier_id: d.supplier?.id,
    purchase_order_id: d.purchase_order_id || null,
    store_id: d.store_id || null,
    source_ref: d.source_ref.trim() || null,
    notes: d.notes.trim() || null,
    lines: d.lines.map((l) => {
      const mode = l.info?.tracking_mode;
      const code = l.supplier_code.trim();
      const quantity = l.quantity.trim();
      // a supplier code names one pack: unless a pack size was given, the whole line is that pack
      const onePack = code && !l.block_size && /^\d+$/.test(quantity) && Number(quantity) >= 1 && Number(quantity) <= 10000 ? quantity : "";
      const blockSize = l.block_size || onePack;
      const split = splitBody(expirySplit(l.info, l), l);
      return {
        sku_id: l.sku?.id,
        quantity,
        lot_code: mode === "lot_quantity" && l.lot_code.trim() ? l.lot_code.trim() : null,
        manufacture_date: l.manufacture_date || null,
        expiry_date: l.expiry_date || null,
        // groups describe one pack, so they leave no pack size to give
        block_size: mode && mode !== "lot_quantity" && blockSize && !split.groups ? Number(blockSize) : null,
        ...split,
        supplier_code: code || null,
        supplier_raw: code && l.supplier_raw ? l.supplier_raw : null,
        override_reason: code && l.override_reason.trim() ? l.override_reason.trim() : null,
        po_line_id: d.purchase_order_id && l.po_line_id ? l.po_line_id : null,
      };
    }),
  };
}

const isBlank = (l: Line) => !l.sku && !l.quantity.trim() && !l.supplier_code.trim();

/** Whether received stock of the line's product waits for inspection (QC pending) or is usable at once. */
function QcOutcome({ requiresQc }: { requiresQc: boolean }) {
  const t = useTranslations("ops.inbound");
  return (
    <span className={`badge badge-${requiresQc ? "warning" : "ok"} has-tip`} data-tip={requiresQc ? t("qcPendingHint") : t("qcReadyHint")}>
      {requiresQc ? t("qcPendingBadge") : t("qcReadyBadge")}
      <span className="visually-hidden">: {requiresQc ? t("qcPendingHint") : t("qcReadyHint")}</span>
    </span>
  );
}

/** Line number of an earlier line with the same supplier code (one code is one pack). */
function firstWithCode(lines: Line[], line: Line): number | null {
  const code = line.supplier_code.trim();
  if (!code) return null;
  const n = lines.findIndex((l) => l.supplier_code.trim() === code);
  return lines[n] === line ? null : n + 1;
}

export function ReceiptView({ id, canWrite, canOverride }: { id: string; canWrite: boolean; canOverride: boolean }) {
  const t = useTranslations("ops.inbound");
  const isNew = id === "new";
  const { data, setData, error, reload, waiting } = useDocument<Receipt>(isNew ? null : `${BASE}/${id}`);
  if (isNew) return <ReceiptEditor receipt={null} canWrite={canWrite} canOverride={canOverride} onSaved={() => undefined} />;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  if (data.status === "draft" && canWrite) return <ReceiptEditor receipt={data} canWrite={canWrite} canOverride={canOverride} onSaved={setData} />;
  return <ReceiptDetail receipt={data} waiting={waiting} back={t("back")} />;
}

interface EditorProps {
  receipt: Receipt | null;
  canWrite: boolean;
  canOverride: boolean;
  onSaved: (r: Receipt) => void;
}

function ReceiptEditor({ receipt, canWrite, canOverride, onSaved }: EditorProps) {
  const t = useTranslations("ops.inbound");
  const td = useTranslations("ops.doc");
  const router = useRouter();
  const places = usePlaces();
  const initial = useMemo<Draft>(
    () => (receipt ? toDraft(receipt) : { facility: null, supplier: null, purchase_order_id: "", store_id: "", source_ref: "", notes: "", lines: [blankLine()] }),
    [receipt],
  );
  const [draft, setDraft] = useState<Draft>(initial);
  const orders = useOpenOrders(draft.supplier?.id ?? null);
  const order = orders.find((o) => o.id === draft.purchase_order_id) ?? null;
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const done = useCallback((r: Receipt) => onSaved(r), [onSaved]);
  const action = useAction<Receipt>(done);
  const dirty = JSON.stringify(toBody(draft)) !== JSON.stringify(toBody(withInfo(initial, draft))) || receipt === null;

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      if (receipt === null) {
        const created = await api<Receipt>(BASE, { method: "POST", body: toBody(draft) });
        router.replace(`/app/inbound/${created.id}`);
      } else {
        const saved = await api<Receipt>(`${BASE}/${receipt.id}`, { method: "PUT", body: toBody(draft), version: receipt.version });
        onSaved(saved);
        setDraft(withInfo(toDraft(saved), draft));
      }
    } catch (failure) {
      setSaveError(failure);
    } finally {
      setSaving(false);
    }
  }

  const actions =
    receipt && canWrite ? (
      <>
        <ConfirmButton
          label={t("post")}
          title={t("postTitle", { number: receipt.number })}
          body={t("postBody")}
          disabled={dirty || receipt.line_count === 0}
          busy={action.busy === "post"}
          onConfirm={() => action.run("post", `${BASE}/${receipt.id}/post`, undefined, receipt.version)}
        />
        <ConfirmButton
          label={td("cancel")}
          title={td("cancelTitle", { number: receipt.number })}
          body={td("cancelBody")}
          danger
          busy={action.busy === "cancel"}
          onConfirm={() => action.run("cancel", `${BASE}/${receipt.id}/cancel`, undefined, receipt.version)}
        />
      </>
    ) : null;

  return (
    <DocFrame
      back={{ href: "/app/inbound", label: t("back") }}
      title={receipt?.number ?? t("new")}
      status={receipt?.status}
      lastError={receipt?.last_error}
      actionError={action.error}
      actions={actions}
    >
      {dirty && receipt ? <p className="field-hint">{td("saveFirst")}</p> : null}
      <form className="doc-form" onSubmit={(e) => void save(e)}>
        <ErrorBanner error={saveError} />
        <section className="form-card" aria-labelledby="delivery-title">
        <h3 id="delivery-title" className="section-title">
          {t("delivery")}
        </h3>
        <div className="form-grid form-grid-3">
          <Picker
            label={t("facility")}
            value={draft.facility}
            required
            resource="catalog/v1/facilities"
            toOption={facilityOption}
            onChange={(facility) => setDraft((d) => ({ ...d, facility }))}
          />
          <Picker
            label={t("supplier")}
            value={draft.supplier}
            required
            resource="catalog/v1/suppliers"
            toOption={supplierOption}
            hint={t("supplierHint")}
            onChange={(supplier) => setDraft((d) => ({ ...d, supplier, purchase_order_id: supplier?.id === d.supplier?.id ? d.purchase_order_id : "" }))}
          />
          {draft.supplier && (orders.length > 0 || draft.purchase_order_id) ? (
            <PoPicker
              orders={orders}
              value={draft.purchase_order_id}
              onChange={(purchase_order_id) => setDraft((d) => ({ ...d, purchase_order_id, lines: d.lines.map((l) => ({ ...l, po_line_id: "" })) }))}
              onAddLines={(open) =>
                setDraft((d) => {
                  const kept = d.lines.filter((l) => !isBlank(l));
                  const added = open.map((o) => ({ ...blankLine(), sku: { id: o.sku_id, label: o.sku_code }, quantity: o.quantity, po_line_id: o.po_line_id }));
                  const facility = d.facility ?? (order ? { id: order.facility_id, label: places.facilityCode(order.facility_id) } : null);
                  return { ...d, facility, lines: [...kept, ...added] };
                })
              }
            />
          ) : null}
          <StoreSelect
            label={t("store")}
            value={draft.store_id}
            stores={places.stores}
            emptyLabel={places.defaultStore ? t("defaultStore", { code: places.defaultStore.code }) : t("defaultStoreAny")}
            onChange={(store_id) => setDraft((d) => ({ ...d, store_id }))}
          />
          <TextField label={t("sourceRef")} hint={t("sourceRefHint")} value={draft.source_ref} max={200} onChange={(source_ref) => setDraft((d) => ({ ...d, source_ref }))} />
          <TextField label={t("notes")} value={draft.notes} max={2000} className="span-2" onChange={(notes) => setDraft((d) => ({ ...d, notes }))} />
        </div>
        </section>
        <ReceiptScan
          supplierId={draft.supplier?.id ?? null}
          lines={draft.lines}
          onSupplier={(supplier) => setDraft((d) => ({ ...d, supplier }))}
          onAdd={(scanned) => {
            const last = draft.lines.at(-1);
            const reuse = last !== undefined && isBlank(last);
            setDraft((d) => {
              const line: Line = { ...blankLine(), ...scanned };
              const tail = d.lines.at(-1);
              return { ...d, lines: tail && isBlank(tail) ? [...d.lines.slice(0, -1), line] : [...d.lines, line] };
            });
            return reuse ? draft.lines.length : draft.lines.length + 1;
          }}
        />
        <LineEditor<Line>
          lines={draft.lines}
          blank={blankLine}
          onChange={(apply) => setDraft((d) => ({ ...d, lines: apply(d.lines) }))}
          head={(line) => (line.info ? <QcOutcome requiresQc={line.info.requires_qc} /> : null)}
          extra={(line, set) => {
            const mode = line.info?.tracking_mode;
            const split = line.info ? expirySplit(line.info) : null;
            return (
              <>
                <PoLineSelect order={order} skuId={line.sku?.id ?? null} value={line.po_line_id} lineKey={line.key} onChange={(po_line_id) => set({ po_line_id })} />
                {mode === "lot_quantity" ? (
                  <TextField label={t("lot")} value={line.lot_code} max={64} code onChange={(lot_code) => set({ lot_code })} />
                ) : null}
                <div className="field">
                  <label htmlFor={`${line.key}-made`} className="field-label">
                    {t("made")}
                  </label>
                  <input
                    id={`${line.key}-made`}
                    type="date"
                    className="input"
                    max={line.expiry_date || undefined}
                    value={line.manufacture_date}
                    onChange={(e) => set({ manufacture_date: e.target.value })}
                  />
                </div>
                <div className="field">
                  <label htmlFor={`${line.key}-exp`} className="field-label">
                    {t("expiry")}
                  </label>
                  <input
                    id={`${line.key}-exp`}
                    type="date"
                    className="input"
                    min={line.manufacture_date || undefined}
                    aria-describedby={line.info?.shelf_life_days ? `${line.key}-exp-hint` : undefined}
                    value={line.expiry_date}
                    onChange={(e) => set({ expiry_date: e.target.value })}
                  />
                  {line.info?.shelf_life_days ? (
                    <p id={`${line.key}-exp-hint`} className="field-hint">
                      {t("expiryHint", { days: line.info.shelf_life_days })}
                    </p>
                  ) : null}
                </div>
                {mode && mode !== "lot_quantity" && line.groups.length === 0 ? (
                  <div className="field">
                    <label htmlFor={`${line.key}-blk`} className="field-label">
                      {t("blockSize")}
                    </label>
                    <input
                      id={`${line.key}-blk`}
                      className="input"
                      type="number"
                      min={1}
                      max={10000}
                      placeholder={line.info?.default_block_size ? String(line.info.default_block_size) : ""}
                      value={line.block_size}
                      onChange={(e) => set({ block_size: e.target.value })}
                    />
                  </div>
                ) : null}
                {split ? <ExpirySplit lineKey={line.key} split={split} fields={line} set={set} /> : null}
                <SupplierLabel
                  lineKey={line.key}
                  fields={line}
                  supplierId={draft.supplier?.id ?? null}
                  sameAs={firstWithCode(draft.lines, line)}
                  canOverride={canOverride}
                  set={set}
                  onSupplier={(supplier) => setDraft((d) => ({ ...d, supplier }))}
                />
              </>
            );
          }}
        />
        <div className="form-actions sticky-actions">
          <span className="field-hint">{dirty ? td("unsaved") : td("allSaved")}</span>
          <button type="submit" className="button button-primary" disabled={saving || !dirty} aria-busy={saving || undefined}>
            {saving ? td("saving") : td("saveDraft")}
          </button>
        </div>
      </form>
    </DocFrame>
  );
}

function ReceiptDetail({ receipt, waiting, back }: { receipt: Receipt; waiting: boolean; back: string }) {
  const t = useTranslations("ops.inbound");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  const dates = useDates();
  const places = usePlaces();
  const codes = [...(receipt.result?.packs ?? []).map((p) => p.code), ...(receipt.result?.stock_items ?? []).filter((i) => !i.pack_id).map((i) => i.code)];
  return (
    <DocFrame back={{ href: "/app/inbound", label: back }} title={receipt.number} status={receipt.status} waiting={waiting} lastError={receipt.last_error}>
      <Facts
        items={[
          [t("facility"), <span key="f" className="code">{receipt.facility_code}</span>],
          [
            t("supplier"),
            receipt.supplier_code ? (
              <span key="sup">
                <span className="code">{receipt.supplier_code}</span> {receipt.supplier_name}
              </span>
            ) : (
              "—"
            ),
          ],
          [
            t("store"),
            receipt.store_id ? (
              <span key="s" className="code">{places.storeCode(receipt.store_id)}</span>
            ) : places.defaultStore ? (
              t("defaultStore", { code: places.defaultStore.code })
            ) : (
              t("defaultStoreAny")
            ),
          ],
          [t("purchaseOrder"), receipt.purchase_order_number ? <span key="po" className="code">{receipt.purchase_order_number}</span> : "—"],
          [t("sourceRef"), receipt.source_ref ?? "—"],
          [tc("created"), <ActedBy key="c" id={receipt.created_by} at={receipt.created_at} date={dates.dateTime} />],
          [t("postedAt"), dates.dateTime(receipt.posted_at)],
          [t("notes"), receipt.notes ?? "—"],
        ]}
      />
      <LinesTable receipt={receipt} qty={qty} date={dates.date} />
      {receipt.status === "posted" ? (
        <section className="settings-section" aria-labelledby="received-title">
          <h3 id="received-title" className="section-title">
            {t("received")}
          </h3>
          <p className="field-hint">{t("receivedHint", { count: codes.length })}</p>
          <div className="row-actions">
            {codes.length > 0 ? (
              <Link href={`/app/print?codes=${encodeURIComponent(codes.slice(0, 500).join(","))}`} className="button button-primary">
                {t("printLabels")}
              </Link>
            ) : null}
            {receipt.inspection_id ? (
              <Link href={`/app/qc/${receipt.inspection_id}`} className="button button-secondary">
                {t("openInspection")}
              </Link>
            ) : null}
          </div>
          <ReceivedStock documentId={receipt.id} inspectionId={receipt.inspection_id} />
        </section>
      ) : null}
    </DocFrame>
  );
}

/** The SKU records of a document's lines (a few per document), for their QC policy. */
function useSkus(ids: string[]): Map<string, Sku> {
  const key = [...new Set(ids)].sort().join(",");
  const [skus, setSkus] = useState<Map<string, Sku>>(new Map());
  useEffect(() => {
    let alive = true;
    Promise.all(key.split(",").filter(Boolean).map((id) => api<Sku>(`catalog/v1/skus/${id}`).catch(() => null))).then((list) => {
      if (alive) setSkus(new Map(list.filter((s): s is Sku => s !== null).map((s) => [s.id, s])));
    });
    return () => {
      alive = false;
    };
  }, [key]);
  return skus;
}

function LinesTable({ receipt, qty, date }: { receipt: Receipt; qty: (v: string) => string; date: (v: string | null) => string }) {
  const t = useTranslations("ops.inbound");
  const tc = useTranslations("ops.cols");
  const skus = useSkus((receipt.lines ?? []).map((l) => l.sku_id));
  return (
    <table className="data-table">
      <caption className="visually-hidden">{tc("lines")}</caption>
      <thead>
        <tr>
          <th scope="col">#</th>
          <th scope="col">{tc("sku")}</th>
          <th scope="col">{tc("quantity")}</th>
          <th scope="col">{t("lot")}</th>
          <th scope="col">{t("made")}</th>
          <th scope="col">{t("expiry")}</th>
          <th scope="col">{t("supplierCode")}</th>
          <th scope="col">{t("qcColumn")}</th>
          {receipt.purchase_order_id ? <th scope="col">{t("acceptedRejected")}</th> : null}
        </tr>
      </thead>
      <tbody>
        {(receipt.lines ?? []).map((l) => {
          const sku = skus.get(l.sku_id);
          return (
            <tr key={l.line_no}>
              <td data-label="#">{l.line_no}</td>
              <td data-label={tc("sku")}>
                <SkuLink id={l.sku_id} code={l.sku_code} />
              </td>
              <td data-label={tc("quantity")}>{qty(l.quantity)}</td>
              <td data-label={t("lot")}>{l.lot_code ?? "—"}</td>
              <td data-label={t("made")}>{date(l.manufacture_date ?? null)}</td>
              <td data-label={t("expiry")}>
                {date(l.expiry_date)}
                {(l.groups ?? []).map((g, n) => (
                  <span key={n} className="cell-meta">
                    {t("split.groupLine", { quantity: qty(g.quantity), date: date(g.expiry_date) })}
                  </span>
                ))}
                {l.unit_expiry?.some(Boolean) ? (
                  <span className="cell-meta">{t("split.unitsCount", { count: l.unit_expiry.filter(Boolean).length })}</span>
                ) : null}
              </td>
              <td data-label={t("supplierCode")}>
                {l.supplier_code ? <span className="code">{l.supplier_code}</span> : "—"}
                {l.override_reason ? <span className="cell-meta">{t("overrideNote", { reason: l.override_reason })}</span> : null}
                {l.override_by ? (
                  <span className="cell-meta">
                    {t.rich("overrideBy", { by: () => <Person id={l.override_by} /> })}
                  </span>
                ) : null}
              </td>
              <td data-label={t("qcColumn")}>
                {sku ? <span className={`badge badge-${sku.requires_qc ? "warning" : "ok"}`}>{sku.requires_qc ? t("qcPendingBadge") : t("qcReadyBadge")}</span> : "—"}
              </td>
              {receipt.purchase_order_id ? (
                <td data-label={t("acceptedRejected")}>
                  {l.accepted_quantity == null ? "—" : `${qty(l.accepted_quantity)} / ${qty(l.rejected_quantity ?? "0")}`}
                </td>
              ) : null}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
