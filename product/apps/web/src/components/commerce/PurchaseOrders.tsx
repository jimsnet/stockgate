"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useId, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { useTaxOptions } from "../catalog/commercial";
import { editableQty, useAction, useDates, useDocument, useLoad, usePlaces, useQty } from "../ops/data";
import { DocFrame } from "../ops/DocFrame";
import { DocList } from "../ops/DocList";
import { LineEditor, newLine, type LineBase } from "../ops/LineEditor";
import { SkuLink } from "../ops/StockLinks";
import { ConfirmButton, ErrorBanner, Facts, facilityOption, Loading, Picker, StatusCell, supplierOption, type Option } from "../ops/ui";
import { PO_STATUSES, type CommerceSettings, type PurchaseOrder, type PurchaseOrderSummary } from "./types";
import { HistoryList, ReasonButton, ReviewNote, Totals, useMoney } from "./ui";

const BASE = "commerce/v1/purchase-orders";
const QTY = /^\d{1,12}(\.\d{1,6})?$/;
const PRICE = /^\d{1,14}(\.\d{1,4})?$/;
const RATE = /^\d{1,12}(\.\d{1,6})?$/;

export function PurchaseOrdersList({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("commerce.po");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  const money = useMoney();
  return (
    <DocList<PurchaseOrderSummary>
      resource={BASE}
      label={t("list")}
      statuses={[...PO_STATUSES]}
      searchLabel={t("search")}
      empty={{ title: t("emptyTitle"), body: t("emptyBody") }}
      create={canWrite ? { href: "/app/purchase-orders/new", label: t("new") } : undefined}
      href={(r) => `/app/purchase-orders/${r.id}`}
      number={(r) => r.number}
      columns={[
        { key: "number", label: tc("number"), render: (r) => r.number },
        { key: "status", label: tc("status"), render: (r) => <StatusCell status={r.status} /> },
        {
          key: "supplier",
          label: t("supplier"),
          render: (r) => (
            <>
              <span className="code">{r.supplier_code}</span>
              <span className="cell-meta">{r.supplier_name}</span>
            </>
          ),
        },
        { key: "facility", label: tc("facility"), render: (r) => <span className="code">{r.facility_code}</span> },
        { key: "total", label: t("total"), render: (r) => <span className="num">{money(r.total, r.currency)}</span>, filter: { kind: "number" } },
        { key: "order_date", label: t("orderDate"), render: (r) => dates.date(r.order_date), filter: { kind: "date" } },
        { key: "expected", label: t("expectedDate"), render: (r) => dates.date(r.expected_date), filter: { kind: "date" } },
      ]}
    />
  );
}

interface LineDraft extends LineBase {
  unit_price: string;
  tax_category: string;
  expected_date: string;
  facility_id: string;
  description: string;
}

interface Draft {
  supplier: Option | null;
  facility: Option | null;
  currency: string;
  exchange_rate: string;
  order_date: string;
  expected_date: string;
  payment_terms_days: string;
  supplier_ref: string;
  notes: string;
  lines: LineDraft[];
}

const blankLine = () => newLine<LineDraft>({ unit_price: "", tax_category: "", expected_date: "", facility_id: "", description: "" });

const EMPTY: Draft = {
  supplier: null,
  facility: null,
  currency: "",
  exchange_rate: "",
  order_date: "",
  expected_date: "",
  payment_terms_days: "",
  supplier_ref: "",
  notes: "",
  lines: [],
};

const toDraft = (po: PurchaseOrder): Draft => ({
  supplier: { id: po.supplier_id, label: po.supplier_code, meta: po.supplier_name },
  facility: { id: po.facility_id, label: po.facility_code, meta: po.facility.name },
  currency: po.currency,
  exchange_rate: po.exchange_rate === "1" ? "" : po.exchange_rate,
  order_date: po.order_date,
  expected_date: po.expected_date ?? "",
  payment_terms_days: String(po.payment_terms_days),
  supplier_ref: po.supplier_ref ?? "",
  notes: po.notes ?? "",
  lines: po.lines.map((l) => ({
    key: l.id,
    sku: { id: l.sku_id, label: l.sku_code, meta: l.sku_name },
    info: null,
    quantity: editableQty(l.quantity),
    unit_price: editableQty(l.unit_price),
    tax_category: l.tax_category ?? "",
    expected_date: l.expected_date && l.expected_date !== po.expected_date ? l.expected_date : "",
    facility_id: l.facility_id === po.facility_id ? "" : l.facility_id,
    description: l.description ?? "",
  })),
});

const orNull = (v: string) => (v.trim() === "" ? null : v.trim());

const toBody = (d: Draft) => ({
  supplier_id: d.supplier?.id,
  facility_id: d.facility?.id,
  currency: orNull(d.currency.toUpperCase()),
  exchange_rate: orNull(d.exchange_rate),
  order_date: orNull(d.order_date),
  expected_date: orNull(d.expected_date),
  payment_terms_days: d.payment_terms_days.trim() === "" ? null : Number(d.payment_terms_days),
  supplier_ref: orNull(d.supplier_ref),
  notes: orNull(d.notes),
  lines: d.lines.map((l) => ({
    sku_id: l.sku?.id,
    quantity: l.quantity.trim(),
    unit_price: orNull(l.unit_price),
    tax_category: orNull(l.tax_category),
    expected_date: orNull(l.expected_date),
    facility_id: orNull(l.facility_id),
    description: orNull(l.description),
  })),
});

const lineInvalid = (l: LineDraft) => !l.sku || !QTY.test(l.quantity.trim()) || Number(l.quantity) <= 0 || (l.unit_price.trim() !== "" && !PRICE.test(l.unit_price.trim()));

interface ViewProps {
  id: string;
  userId: string;
  canWrite: boolean;
  canApprove: boolean;
  canBill: boolean;
}

export function PurchaseOrderView({ id, userId, canWrite, canApprove, canBill }: ViewProps) {
  const isNew = id === "new";
  const { data, setData, error, reload } = useDocument<PurchaseOrder>(isNew ? null : `${BASE}/${id}`);
  const { data: settings } = useLoad<CommerceSettings>("commerce/v1/settings");
  if (isNew) return <PurchaseOrderEditor order={null} onSaved={() => undefined} actions={null} />;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const actions = <OrderActions order={data} onChange={setData} userId={userId} canWrite={canWrite} canApprove={canApprove} canBill={canBill} settings={settings} />;
  if (data.status === "draft" && canWrite) return <PurchaseOrderEditor order={data} onSaved={setData} actions={actions} />;
  return <PurchaseOrderDetail order={data} actions={actions} />;
}

function OrderActions({
  order,
  onChange,
  userId,
  canWrite,
  canApprove,
  canBill,
  settings,
}: {
  order: PurchaseOrder;
  onChange: (po: PurchaseOrder) => void;
  userId: string;
  canWrite: boolean;
  canApprove: boolean;
  canBill: boolean;
  settings: CommerceSettings | null;
}) {
  const t = useTranslations("commerce.po");
  const action = useAction<PurchaseOrder>(onChange);
  const go = (name: string, body?: unknown) => action.run(name, `${BASE}/${order.id}/${name}`, body, order.version);
  const s = order.status;
  const own = order.created_by === userId && settings !== null && !settings.allow_self_approval;
  const received = order.lines.some((l) => Number(l.received_qty) > 0);
  return (
    <>
      {s !== "draft" ? (
        <Link href={`/app/purchase-orders/${order.id}/print`} className="button button-secondary">
          {t("print")}
        </Link>
      ) : null}
      {canBill && order.lines.some((l) => Number(l.billable_qty) > 0) ? (
        <Link href={`/app/supplier-bills/new?po=${order.id}`} className="button button-secondary">
          {t("enterBill")}
        </Link>
      ) : null}
      {s === "draft" && canWrite ? (
        <ConfirmButton
          label={t("submit")}
          title={t("submitTitle", { number: order.number })}
          body={t("submitBody")}
          disabled={order.line_count === 0}
          busy={action.busy === "submit"}
          onConfirm={() => go("submit")}
        />
      ) : null}
      {s === "submitted" && canApprove ? (
        <>
          <ConfirmButton
            label={t("approve")}
            title={t("approveTitle", { number: order.number })}
            body={own ? t("ownOrder") : t("approveBody")}
            disabled={own}
            busy={action.busy === "approve"}
            onConfirm={() => go("approve")}
          />
          <ReasonButton
            label={t("reject")}
            title={t("rejectTitle", { number: order.number })}
            fieldLabel={t("rejectNote")}
            danger
            busy={action.busy === "reject"}
            onSubmit={(reason) => go("reject", { reason })}
          />
        </>
      ) : null}
      {s === "submitted" && canWrite ? (
        <ConfirmButton
          label={t("withdraw")}
          title={t("withdrawTitle", { number: order.number })}
          body={t("withdrawBody")}
          className="button button-secondary"
          busy={action.busy === "withdraw"}
          onConfirm={() => go("withdraw")}
        />
      ) : null}
      {s === "approved" && canWrite ? (
        <ConfirmButton
          label={t("send")}
          title={t("sendTitle", { number: order.number })}
          body={t("sendBody")}
          busy={action.busy === "send"}
          onConfirm={() => go("send")}
        />
      ) : null}
      {(s === "approved" || s === "sent" || s === "partially_received") && canWrite && received ? (
        <ReasonButton
          label={t("shortClose")}
          title={t("shortCloseTitle", { number: order.number })}
          fieldLabel={t("reason")}
          busy={action.busy === "short-close"}
          onSubmit={(reason) => go("short-close", { reason })}
        />
      ) : null}
      {(s === "draft" || s === "approved" || s === "sent") && canWrite && !received ? (
        <ReasonButton
          label={t("cancel")}
          title={t("cancelTitle", { number: order.number })}
          fieldLabel={t("reason")}
          danger
          busy={action.busy === "cancel"}
          onSubmit={(reason) => go("cancel", { reason })}
        />
      ) : null}
      {action.error ? (
        <div className="doc-actions-error">
          <ErrorBanner error={action.error} />
        </div>
      ) : null}
    </>
  );
}

function PurchaseOrderEditor({ order, onSaved, actions }: { order: PurchaseOrder | null; onSaved: (po: PurchaseOrder) => void; actions: React.ReactNode }) {
  const t = useTranslations("commerce.po");
  const td = useTranslations("ops.doc");
  const router = useRouter();
  const places = usePlaces();
  const tax = useTaxOptions();
  const money = useMoney();
  const ids = { currency: useId(), rate: useId(), orderDate: useId(), expected: useId(), terms: useId(), ref: useId(), notes: useId() };
  const initial = useMemo<Draft>(() => (order ? toDraft(order) : { ...EMPTY, lines: [blankLine()] }), [order]);
  const [draft, setDraft] = useState<Draft | null>(null);
  const current = draft ?? initial;
  const update = (patch: Partial<Draft>) => setDraft((d) => ({ ...(d ?? initial), ...patch }));
  const setLines = (apply: (lines: LineDraft[]) => LineDraft[]) => setDraft((d) => ({ ...(d ?? initial), lines: apply((d ?? initial).lines) }));
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const dirty = order === null || JSON.stringify(toBody(current)) !== JSON.stringify(toBody(initial));
  const invalid =
    !current.supplier ||
    !current.facility ||
    current.lines.some(lineInvalid) ||
    (current.exchange_rate.trim() !== "" && !RATE.test(current.exchange_rate.trim()));

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      if (order === null) {
        const created = await api<PurchaseOrder>(BASE, { method: "POST", body: toBody(current) });
        router.replace(`/app/purchase-orders/${created.id}`);
      } else {
        onSaved(await api<PurchaseOrder>(`${BASE}/${order.id}`, { method: "PUT", body: toBody(current), version: order.version }));
        setDraft(null);
      }
    } catch (failure) {
      setSaveError(failure);
    } finally {
      setSaving(false);
    }
  }

  return (
    <DocFrame back={{ href: "/app/purchase-orders", label: t("back") }} title={order?.number ?? t("new")} status={order?.status} actions={dirty ? null : actions}>
      {order?.review_note ? <ReviewNote note={order.review_note} /> : null}
      {dirty && order ? <p className="field-hint">{td("saveFirst")}</p> : null}
      <form className="doc-form" onSubmit={(e) => void save(e)}>
        <ErrorBanner error={saveError} />
        <div className="form-grid">
          <Picker label={t("supplier")} value={current.supplier} required resource="catalog/v1/suppliers" toOption={supplierOption} onChange={(supplier) => update({ supplier })} />
          <Picker label={t("facility")} hint={t("facilityHint")} value={current.facility} required resource="catalog/v1/facilities" toOption={facilityOption} onChange={(facility) => update({ facility })} />
          <div className="field">
            <label htmlFor={ids.orderDate} className="field-label">
              {t("orderDate")}
            </label>
            <input id={ids.orderDate} type="date" className="input" value={current.order_date} onChange={(e) => update({ order_date: e.target.value })} />
            <p className="field-hint">{t("orderDateHint")}</p>
          </div>
          <div className="field">
            <label htmlFor={ids.expected} className="field-label">
              {t("expectedDate")}
            </label>
            <input id={ids.expected} type="date" className="input" value={current.expected_date} onChange={(e) => update({ expected_date: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor={ids.currency} className="field-label">
              {t("currency")}
            </label>
            <input
              id={ids.currency}
              className="input input-code"
              maxLength={3}
              pattern="[A-Za-z]{3}"
              placeholder={t("currencyDefault")}
              value={current.currency}
              onChange={(e) => update({ currency: e.target.value.toUpperCase() })}
            />
          </div>
          <div className="field">
            <label htmlFor={ids.rate} className="field-label">
              {t("exchangeRate")}
            </label>
            <input id={ids.rate} className="input" inputMode="decimal" value={current.exchange_rate} onChange={(e) => update({ exchange_rate: e.target.value })} aria-describedby={`${ids.rate}-hint`} />
            <p id={`${ids.rate}-hint`} className="field-hint">
              {t("exchangeRateHint")}
            </p>
          </div>
          <div className="field">
            <label htmlFor={ids.terms} className="field-label">
              {t("paymentTerms")}
            </label>
            <input id={ids.terms} type="number" min={0} max={365} className="input" placeholder={t("termsDefault")} value={current.payment_terms_days} onChange={(e) => update({ payment_terms_days: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor={ids.ref} className="field-label">
              {t("supplierRef")}
            </label>
            <input id={ids.ref} className="input" maxLength={200} value={current.supplier_ref} onChange={(e) => update({ supplier_ref: e.target.value })} />
          </div>
          <div className="field field-row">
            <label htmlFor={ids.notes} className="field-label">
              {t("notes")}
            </label>
            <textarea id={ids.notes} className="input" rows={2} maxLength={2000} value={current.notes} onChange={(e) => update({ notes: e.target.value })} />
          </div>
        </div>

        <p className="field-hint">{t("linesHint")}</p>
        <LineEditor<LineDraft>
          lines={current.lines}
          onChange={setLines}
          blank={blankLine}
          extra={(l, set) => {
            const saved = order?.lines.find((x) => x.id === l.key);
            return (
              <>
                <LineInput label={t("unitPrice")} value={l.unit_price} placeholder={t("priceDefault")} invalid={l.unit_price !== "" && !PRICE.test(l.unit_price.trim())} onChange={(unit_price) => set({ unit_price })} />
                <LineSelect label={t("taxCategory")} value={l.tax_category} emptyLabel={t("categoryDefault")} options={tax.categories} onChange={(tax_category) => set({ tax_category })} />
                <LineDate label={t("expectedDate")} value={l.expected_date} onChange={(expected_date) => set({ expected_date })} />
                <LineSelect
                  label={t("deliverTo")}
                  value={l.facility_id}
                  emptyLabel={t("deliverDefault")}
                  options={places.facilities.map((f) => ({ value: f.id, label: `${f.code} · ${f.name}` }))}
                  onChange={(facility_id) => set({ facility_id })}
                />
                {saved && order ? (
                  <p className="field-hint line-span-2">
                    {t("savedAmount", { net: money(saved.net_amount, order.currency), tax: money(saved.tax_amount, order.currency) })}
                  </p>
                ) : null}
              </>
            );
          }}
        />

        {order && !dirty ? <Totals subtotal={order.subtotal} taxes={order.taxes} taxTotal={order.tax_total} total={order.total} currency={order.currency} /> : null}
        {dirty ? <p className="field-hint">{t("totalsOnSave")}</p> : null}
        <div className="form-actions">
          <button type="submit" className="button button-primary" disabled={saving || !dirty || invalid} aria-busy={saving || undefined}>
            {saving ? td("saving") : td("saveDraft")}
          </button>
        </div>
      </form>
    </DocFrame>
  );
}

function LineInput({ label, value, onChange, required, invalid, placeholder }: { label: string; value: string; onChange: (v: string) => void; required?: boolean; invalid?: boolean; placeholder?: string }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id} className="field-label">
        {label}
        {required ? <span aria-hidden="true"> *</span> : null}
      </label>
      <input
        id={id}
        className="input input-qty"
        inputMode="decimal"
        autoComplete="off"
        required={required}
        placeholder={placeholder}
        aria-invalid={invalid || undefined}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </div>
  );
}

function LineSelect({ label, value, onChange, options, emptyLabel }: { label: string; value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; emptyLabel: string }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id} className="field-label">
        {label}
      </label>
      <select id={id} className="select" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{emptyLabel}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}

function LineDate({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id} className="field-label">
        {label}
      </label>
      <input id={id} type="date" className="input" value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

function PurchaseOrderDetail({ order, actions }: { order: PurchaseOrder; actions: React.ReactNode }) {
  const t = useTranslations("commerce.po");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  const dates = useDates();
  const money = useMoney();
  const places = usePlaces();
  return (
    <DocFrame back={{ href: "/app/purchase-orders", label: t("back") }} title={order.number} status={order.status} actions={actions}>
      {order.review_note && order.status !== "draft" ? <ReviewNote note={order.review_note} /> : null}
      <Facts
        items={[
          [t("supplier"), <span key="s"><span className="code">{order.supplier_code}</span> · {order.supplier_name}</span>],
          [t("facility"), <span key="f" className="code">{order.facility_code}</span>],
          [t("orderDate"), dates.date(order.order_date)],
          [t("expectedDate"), dates.date(order.expected_date)],
          [t("currency"), order.exchange_rate === "1" ? order.currency : `${order.currency} × ${order.exchange_rate}`],
          [t("paymentTerms"), t("days", { days: order.payment_terms_days })],
          [t("place"), order.place ? t(`places.${order.place}`) : "—"],
          [t("supplierRef"), order.supplier_ref ?? "—"],
          [t("approvedBy"), order.approved_by ? `${order.approved_by} · ${dates.dateTime(order.approved_at)}` : "—"],
          [t("tolerance"), `${order.over_receipt_tolerance_pct} %`],
          [t("notes"), order.notes ?? "—"],
        ]}
      />
      <div className="table-scroll">
        <table className="data-table">
          <caption className="section-title">{t("lines")}</caption>
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">{tc("sku")}</th>
              <th scope="col">{t("deliverTo")}</th>
              <th scope="col" className="num">{t("ordered")}</th>
              <th scope="col" className="num">{t("unitPrice")}</th>
              <th scope="col" className="num">{t("net")}</th>
              <th scope="col" className="num">{t("taxShort")}</th>
              <th scope="col" className="num">{t("received")}</th>
              <th scope="col" className="num">{t("accepted")}</th>
              <th scope="col" className="num">{t("rejected")}</th>
              <th scope="col" className="num">{t("billed")}</th>
              <th scope="col" className="num">{t("open")}</th>
            </tr>
          </thead>
          <tbody>
            {order.lines.map((l) => (
              <tr key={l.id}>
                <td data-label="#">{l.line_no}</td>
                <td data-label={tc("sku")}>
                  <SkuLink id={l.sku_id} code={l.sku_code} />
                  <span className="cell-meta">{l.sku_name}</span>
                </td>
                <td data-label={t("deliverTo")} className="code">
                  {places.facilityCode(l.facility_id)}
                  {l.expected_date ? <span className="cell-meta">{dates.date(l.expected_date)}</span> : null}
                </td>
                <td data-label={t("ordered")} className="num">
                  {qty(l.quantity)} {l.uom_code}
                </td>
                <td data-label={t("unitPrice")} className="num">
                  {money(l.unit_price, order.currency)}
                </td>
                <td data-label={t("net")} className="num">
                  {money(l.net_amount, order.currency)}
                </td>
                <td data-label={t("taxShort")} className="num">
                  {money(l.tax_amount, order.currency)}
                  <span className="cell-meta">
                    {l.tax_category} · {l.tax_rate} %
                  </span>
                </td>
                <td data-label={t("received")} className="num">
                  {qty(l.received_qty)}
                </td>
                <td data-label={t("accepted")} className="num">
                  {qty(l.accepted_qty)}
                </td>
                <td data-label={t("rejected")} className="num">
                  {qty(l.rejected_qty)}
                </td>
                <td data-label={t("billed")} className="num">
                  {qty(l.billed_qty)}
                </td>
                <td data-label={t("open")} className="num">
                  {qty(l.open_qty)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Totals subtotal={order.subtotal} taxes={order.taxes} taxTotal={order.tax_total} total={order.total} currency={order.currency} />
      <HistoryList history={order.history} />
    </DocFrame>
  );
}
