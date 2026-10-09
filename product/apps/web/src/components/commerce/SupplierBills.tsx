"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useId, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { useTaxOptions } from "../catalog/commercial";
import { editableQty, useAction, useDates, useDocument, useLoad, useQty } from "../ops/data";
import { DocFrame } from "../ops/DocFrame";
import { DocList } from "../ops/DocList";
import { SkuLink } from "../ops/StockLinks";
import { ConfirmButton, ErrorBanner, Facts, Loading, Picker, StatusCell, supplierOption, type Option } from "../ops/ui";
import { BILL_STATUSES, type Bill, type BillSummary, type CommerceSettings, type PurchaseOrder, type PurchaseOrderSummary } from "./types";
import { HistoryList, Person, ReasonButton, ReviewNote, Totals, useMoney } from "./ui";

const BASE = "commerce/v1/supplier-bills";
const ORDERS = "commerce/v1/purchase-orders";
const BILLABLE_ORDERS = ["approved", "sent", "partially_received", "received", "closed", "short_closed"];
const QTY = /^\d{1,12}(\.\d{1,6})?$/;
const PRICE = /^\d{1,14}(\.\d{1,4})?$/;
const RATE = /^\d{1,12}(\.\d{1,6})?$/;

export function SupplierBillsList({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("commerce.bill");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  const money = useMoney();
  return (
    <DocList<BillSummary>
      resource={BASE}
      label={t("list")}
      statuses={[...BILL_STATUSES]}
      searchLabel={t("search")}
      empty={{ title: t("emptyTitle"), body: t("emptyBody") }}
      create={canWrite ? { href: "/app/supplier-bills/new", label: t("new") } : undefined}
      href={(r) => `/app/supplier-bills/${r.id}`}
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
        { key: "invoice", label: t("invoiceNo"), render: (r) => <span className="code">{r.supplier_invoice_no}</span> },
        { key: "order", label: t("order"), render: (r) => <span className="code">{r.purchase_order_number}</span> },
        { key: "total", label: t("total"), render: (r) => <span className="num">{money(r.total, r.currency)}</span>, filter: { kind: "number" } },
        { key: "outstanding", label: t("outstanding"), render: (r) => <span className="num">{money(r.outstanding, r.currency)}</span>, filter: { kind: "number" } },
        { key: "due", label: t("dueDate"), render: (r) => dates.date(r.due_date), filter: { kind: "date" } },
      ]}
    />
  );
}

interface LineDraft {
  po_line_id: string;
  quantity: string;
  unit_price: string;
  tax_category: string;
}

interface Draft {
  supplier: Option | null;
  purchase_order_id: string;
  supplier_invoice_no: string;
  supplier_invoice_date: string;
  bill_date: string;
  due_date: string;
  exchange_rate: string;
  notes: string;
  lines: Record<string, LineDraft>;
}

const EMPTY: Draft = {
  supplier: null,
  purchase_order_id: "",
  supplier_invoice_no: "",
  supplier_invoice_date: "",
  bill_date: "",
  due_date: "",
  exchange_rate: "",
  notes: "",
  lines: {},
};

const toDraft = (b: Bill): Draft => ({
  supplier: { id: b.supplier_id, label: b.supplier_code, meta: b.supplier_name },
  purchase_order_id: b.purchase_order_id,
  supplier_invoice_no: b.supplier_invoice_no,
  supplier_invoice_date: b.supplier_invoice_date,
  bill_date: b.bill_date,
  due_date: b.due_date,
  exchange_rate: b.exchange_rate === "1" ? "" : b.exchange_rate,
  notes: b.notes ?? "",
  lines: Object.fromEntries(
    b.lines.map((l) => [l.po_line_id, { po_line_id: l.po_line_id, quantity: editableQty(l.quantity), unit_price: editableQty(l.unit_price), tax_category: l.tax_category ?? "" }]),
  ),
});

const orNull = (v: string) => (v.trim() === "" ? null : v.trim());

const toBody = (d: Draft) => ({
  purchase_order_id: d.purchase_order_id,
  supplier_invoice_no: d.supplier_invoice_no.trim(),
  supplier_invoice_date: d.supplier_invoice_date,
  bill_date: orNull(d.bill_date),
  due_date: orNull(d.due_date),
  exchange_rate: orNull(d.exchange_rate),
  notes: orNull(d.notes),
  lines: Object.values(d.lines)
    .filter((l) => l.quantity.trim() !== "")
    .map((l) => ({ po_line_id: l.po_line_id, quantity: l.quantity.trim(), unit_price: orNull(l.unit_price), tax_category: orNull(l.tax_category) })),
});

/** Lines prefilled from the order: what was accepted and is not yet billed. */
const linesFrom = (order: PurchaseOrder): Record<string, LineDraft> =>
  Object.fromEntries(
    order.lines.map((l) => [
      l.id,
      { po_line_id: l.id, quantity: Number(l.billable_qty) > 0 ? editableQty(l.billable_qty) : "", unit_price: "", tax_category: "" },
    ]),
  );

interface ViewProps {
  id: string;
  userId: string;
  orderId: string | null;
  canWrite: boolean;
  canPay: boolean;
  canApprove: boolean;
}

export function SupplierBillView({ id, userId, orderId, canWrite, canPay, canApprove }: ViewProps) {
  const isNew = id === "new";
  const { data, setData, error, reload } = useDocument<Bill>(isNew ? null : `${BASE}/${id}`);
  const { data: settings } = useLoad<CommerceSettings>("commerce/v1/settings");
  if (isNew) return <BillEditor bill={null} orderId={orderId} onSaved={() => undefined} actions={null} />;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const actions = <BillActions bill={data} onChange={setData} userId={userId} canWrite={canWrite} canPay={canPay} canApprove={canApprove} settings={settings} />;
  if (data.status === "draft" && canWrite) return <BillEditor bill={data} orderId={null} onSaved={setData} actions={actions} />;
  return <BillDetail bill={data} actions={actions} />;
}

function BillActions({
  bill,
  onChange,
  userId,
  canWrite,
  canPay,
  canApprove,
  settings,
}: {
  bill: Bill;
  onChange: (b: Bill) => void;
  userId: string;
  canWrite: boolean;
  canPay: boolean;
  canApprove: boolean;
  settings: CommerceSettings | null;
}) {
  const t = useTranslations("commerce.bill");
  const action = useAction<Bill>(onChange);
  const go = (name: string, body?: unknown) => action.run(name, `${BASE}/${bill.id}/${name}`, body, bill.version);
  const s = bill.status;
  const own = bill.created_by === userId && settings !== null && !settings.allow_self_approval;
  return (
    <>
      {s === "draft" && canWrite ? (
        <ConfirmButton label={t("match")} title={t("matchTitle", { number: bill.number })} body={t("matchBody")} busy={action.busy === "match"} onConfirm={() => go("match")} />
      ) : null}
      {s === "matched" && canPay ? (
        <ConfirmButton
          label={t("approve")}
          title={t("approveTitle", { number: bill.number })}
          body={own ? t("ownBill") : t("approveBody")}
          disabled={own}
          busy={action.busy === "approve"}
          onConfirm={() => go("approve")}
        />
      ) : null}
      {s === "exception" && canApprove ? (
        <ReasonButton
          label={t("override")}
          title={t("overrideTitle", { number: bill.number })}
          fieldLabel={t("overrideReason")}
          disabled={own}
          busy={action.busy === "approve"}
          onSubmit={(reason) => go("approve", { reason })}
        />
      ) : null}
      {(s === "matched" || s === "exception") && canWrite ? (
        <ConfirmButton
          label={t("reopen")}
          title={t("reopenTitle", { number: bill.number })}
          body={t("reopenBody")}
          className="button button-secondary"
          busy={action.busy === "reopen"}
          onConfirm={() => go("reopen")}
        />
      ) : null}
      {(s === "approved" || s === "partially_paid") && canPay ? (
        <Link href={`/app/payments/new?direction=out&party=${bill.supplier_id}&document=${bill.id}`} className="button button-primary">
          {t("pay")}
        </Link>
      ) : null}
      {(s === "draft" || s === "matched" || s === "exception" || s === "approved") && canWrite && Number(bill.paid_amount) === 0 ? (
        <ReasonButton
          label={t("cancel")}
          title={t("cancelTitle", { number: bill.number })}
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

function BillEditor({ bill, orderId, onSaved, actions }: { bill: Bill | null; orderId: string | null; onSaved: (b: Bill) => void; actions: React.ReactNode }) {
  const t = useTranslations("commerce.bill");
  const tp = useTranslations("commerce.po");
  const td = useTranslations("ops.doc");
  const tc = useTranslations("ops.cols");
  const router = useRouter();
  const qty = useQty();
  const money = useMoney();
  const tax = useTaxOptions();
  const ids = { order: useId(), invoiceNo: useId(), invoiceDate: useId(), billDate: useId(), due: useId(), rate: useId(), notes: useId() };
  const initial = useMemo<Draft>(() => (bill ? toDraft(bill) : { ...EMPTY, purchase_order_id: orderId ?? "" }), [bill, orderId]);
  const [draft, setDraft] = useState<Draft | null>(null);
  const current = draft ?? initial;
  const update = (patch: Partial<Draft>) => setDraft((d) => ({ ...(d ?? initial), ...patch }));
  const { data: order } = useLoad<PurchaseOrder>(current.purchase_order_id ? `${ORDERS}/${current.purchase_order_id}` : null);
  const supplierId = current.supplier?.id ?? order?.supplier_id ?? null;
  const orderQuery = useMemo(() => ({ supplier_id: supplierId ?? "", status: BILLABLE_ORDERS, limit: "100" }), [supplierId]);
  const { data: orders } = useLoad<{ items: PurchaseOrderSummary[] }>(supplierId ? ORDERS : null, orderQuery);
  // until lines are touched, a freshly chosen order offers what was accepted and is not yet billed
  const withLines = (d: Draft): Draft => (Object.keys(d.lines).length === 0 && order && order.id === d.purchase_order_id ? { ...d, lines: linesFrom(order) } : d);
  const effective = withLines(current);
  const setLine = (poLineId: string, patch: Partial<LineDraft>) =>
    setDraft((d) => {
      const base = withLines(d ?? initial);
      const line = base.lines[poLineId] ?? { po_line_id: poLineId, quantity: "", unit_price: "", tax_category: "" };
      return { ...base, lines: { ...base.lines, [poLineId]: { ...line, ...patch } } };
    });
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const body = toBody(effective);
  const dirty = bill === null || JSON.stringify(body) !== JSON.stringify(toBody(initial));
  const invalid =
    !effective.purchase_order_id ||
    !effective.supplier_invoice_no.trim() ||
    !effective.supplier_invoice_date ||
    body.lines.length === 0 ||
    Object.values(effective.lines).some(
      (l) => (l.quantity.trim() !== "" && (!QTY.test(l.quantity.trim()) || Number(l.quantity) <= 0)) || (l.unit_price.trim() !== "" && !PRICE.test(l.unit_price.trim())),
    ) ||
    (effective.exchange_rate.trim() !== "" && !RATE.test(effective.exchange_rate.trim()));

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      if (bill === null) {
        const created = await api<Bill>(BASE, { method: "POST", body });
        router.replace(`/app/supplier-bills/${created.id}`);
      } else {
        onSaved(await api<Bill>(`${BASE}/${bill.id}`, { method: "PUT", body, version: bill.version }));
        setDraft(null);
      }
    } catch (failure) {
      setSaveError(failure);
    } finally {
      setSaving(false);
    }
  }

  const orderOptions = orders?.items ?? [];
  return (
    <DocFrame back={{ href: "/app/supplier-bills", label: t("back") }} title={bill?.number ?? t("new")} status={bill?.status} actions={dirty ? null : actions}>
      {bill?.review_note ? <ReviewNote note={bill.review_note} /> : null}
      {dirty && bill ? <p className="field-hint">{td("saveFirst")}</p> : null}
      <form className="doc-form" onSubmit={(e) => void save(e)}>
        <ErrorBanner error={saveError} />
        <div className="form-grid">
          <Picker
            label={t("supplier")}
            value={current.supplier ?? (order ? { id: order.supplier_id, label: order.supplier_code, meta: order.supplier_name } : null)}
            required
            resource="catalog/v1/suppliers"
            toOption={supplierOption}
            onChange={(supplier) => update({ supplier, purchase_order_id: "", lines: {} })}
          />
          <div className="field">
            <label htmlFor={ids.order} className="field-label">
              {t("order")}
              <span aria-hidden="true"> *</span>
            </label>
            <select
              id={ids.order}
              className="select"
              required
              value={current.purchase_order_id}
              disabled={!supplierId}
              onChange={(e) => update({ purchase_order_id: e.target.value, lines: {} })}
              aria-describedby={`${ids.order}-hint`}
            >
              <option value="">{t("chooseOrder")}</option>
              {order && !orderOptions.some((o) => o.id === order.id) ? <option value={order.id}>{order.number}</option> : null}
              {orderOptions.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.number} · {money(o.total, o.currency)}
                </option>
              ))}
            </select>
            <p id={`${ids.order}-hint`} className="field-hint">
              {t("orderHint")}
            </p>
          </div>
          <div className="field">
            <label htmlFor={ids.invoiceNo} className="field-label">
              {t("invoiceNo")}
              <span aria-hidden="true"> *</span>
            </label>
            <input id={ids.invoiceNo} className="input input-code" required maxLength={50} value={current.supplier_invoice_no} onChange={(e) => update({ supplier_invoice_no: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor={ids.invoiceDate} className="field-label">
              {t("invoiceDate")}
              <span aria-hidden="true"> *</span>
            </label>
            <input id={ids.invoiceDate} type="date" className="input" required value={current.supplier_invoice_date} onChange={(e) => update({ supplier_invoice_date: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor={ids.billDate} className="field-label">
              {t("billDate")}
            </label>
            <input id={ids.billDate} type="date" className="input" value={current.bill_date} onChange={(e) => update({ bill_date: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor={ids.due} className="field-label">
              {t("dueDate")}
            </label>
            <input id={ids.due} type="date" className="input" value={current.due_date} onChange={(e) => update({ due_date: e.target.value })} aria-describedby={`${ids.due}-hint`} />
            <p id={`${ids.due}-hint`} className="field-hint">
              {order ? t("dueHint", { days: order.payment_terms_days }) : null}
            </p>
          </div>
          {order && order.exchange_rate !== "1" ? (
            <div className="field">
              <label htmlFor={ids.rate} className="field-label">
                {tp("exchangeRate")}
              </label>
              <input id={ids.rate} className="input" inputMode="decimal" placeholder={order.exchange_rate} value={current.exchange_rate} onChange={(e) => update({ exchange_rate: e.target.value })} />
            </div>
          ) : null}
          <div className="field field-row">
            <label htmlFor={ids.notes} className="field-label">
              {tp("notes")}
            </label>
            <textarea id={ids.notes} className="input" rows={2} maxLength={2000} value={current.notes} onChange={(e) => update({ notes: e.target.value })} />
          </div>
        </div>

        {order ? (
          <>
            <p className="field-hint">{t("linesHint")}</p>
            <div className="table-scroll">
              <table className="data-table">
                <caption className="section-title">{t("lines")}</caption>
                <thead>
                  <tr>
                    <th scope="col">#</th>
                    <th scope="col">{tc("sku")}</th>
                    <th scope="col" className="num">{tp("ordered")}</th>
                    <th scope="col" className="num">{tp("accepted")}</th>
                    <th scope="col" className="num">{t("billed")}</th>
                    <th scope="col">{t("billQty")}</th>
                    <th scope="col">{tp("unitPrice")}</th>
                    <th scope="col">{tp("taxCategory")}</th>
                  </tr>
                </thead>
                <tbody>
                  {order.lines.map((l) => {
                    const line = effective.lines[l.id] ?? { po_line_id: l.id, quantity: "", unit_price: "", tax_category: "" };
                    return (
                      <tr key={l.id}>
                        <td data-label="#">{l.line_no}</td>
                        <td data-label={tc("sku")}>
                          <span className="code">{l.sku_code}</span>
                          <span className="cell-meta">{l.sku_name}</span>
                        </td>
                        <td data-label={tp("ordered")} className="num">
                          {qty(l.quantity)} {l.uom_code}
                        </td>
                        <td data-label={tp("accepted")} className="num">
                          {qty(l.accepted_qty)}
                        </td>
                        <td data-label={t("billed")} className="num">
                          {qty(l.billed_qty)}
                        </td>
                        <td data-label={t("billQty")}>
                          <input
                            className="input input-qty"
                            inputMode="decimal"
                            aria-label={t("billQtyFor", { sku: l.sku_code })}
                            aria-invalid={(line.quantity.trim() !== "" && !QTY.test(line.quantity.trim())) || undefined}
                            value={line.quantity}
                            onChange={(e) => setLine(l.id, { quantity: e.target.value })}
                          />
                        </td>
                        <td data-label={tp("unitPrice")}>
                          <input
                            className="input input-qty"
                            inputMode="decimal"
                            aria-label={t("priceFor", { sku: l.sku_code })}
                            placeholder={editableQty(l.unit_price)}
                            value={line.unit_price}
                            onChange={(e) => setLine(l.id, { unit_price: e.target.value })}
                          />
                        </td>
                        <td data-label={tp("taxCategory")}>
                          <select className="select" aria-label={t("categoryFor", { sku: l.sku_code })} value={line.tax_category} onChange={(e) => setLine(l.id, { tax_category: e.target.value })}>
                            <option value="">{l.tax_category ?? tp("categoryDefault")}</option>
                            {tax.categories.map((c) => (
                              <option key={c.value} value={c.value}>
                                {c.label}
                              </option>
                            ))}
                          </select>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        ) : null}

        {bill && !dirty ? <Totals subtotal={bill.subtotal} taxes={bill.taxes} taxTotal={bill.tax_total} total={bill.total} currency={bill.currency} /> : null}
        {dirty ? <p className="field-hint">{tp("totalsOnSave")}</p> : null}
        <div className="form-actions">
          <button type="submit" className="button button-primary" disabled={saving || !dirty || invalid} aria-busy={saving || undefined}>
            {saving ? td("saving") : td("saveDraft")}
          </button>
        </div>
      </form>
    </DocFrame>
  );
}

function BillDetail({ bill, actions }: { bill: Bill; actions: React.ReactNode }) {
  const t = useTranslations("commerce.bill");
  const tp = useTranslations("commerce.po");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  const dates = useDates();
  const money = useMoney();
  const tpay = useTranslations("commerce.payment");
  return (
    <DocFrame back={{ href: "/app/supplier-bills", label: t("back") }} title={bill.number} status={bill.status} actions={actions}>
      {bill.review_note && bill.status === "cancelled" ? <ReviewNote note={bill.review_note} /> : null}
      {bill.status === "exception" ? (
        <p className="banner banner-warning" role="note">
          {t("exceptionBanner", { count: bill.exception_count })}
        </p>
      ) : null}
      <Facts
        items={[
          [t("supplier"), <span key="s"><span className="code">{bill.supplier_code}</span> · {bill.supplier_name}</span>],
          [t("order"), <Link key="o" className="link code" href={`/app/purchase-orders/${bill.purchase_order_id}`}>{bill.purchase_order_number}</Link>],
          [t("invoiceNo"), <span key="i" className="code">{bill.supplier_invoice_no}</span>],
          [t("invoiceDate"), dates.date(bill.supplier_invoice_date)],
          [t("billDate"), dates.date(bill.bill_date)],
          [t("dueDate"), dates.date(bill.due_date)],
          [tp("currency"), bill.exchange_rate === "1" ? bill.currency : `${bill.currency} × ${bill.exchange_rate}`],
          [t("tolerance"), `${bill.price_tolerance_pct} %`],
          [t("approvedBy"), bill.approved_by ? <span key="a"><Person id={bill.approved_by} /> · {dates.dateTime(bill.approved_at)}</span> : "—"],
          [t("overrideReason"), bill.override_reason ?? "—"],
          [t("paid"), money(bill.paid_amount, bill.currency)],
          [t("outstanding"), money(bill.outstanding, bill.currency)],
        ]}
      />
      <div className="table-scroll">
        <table className="data-table">
          <caption className="section-title">{t("lines")}</caption>
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">{tc("sku")}</th>
              <th scope="col" className="num">{t("billQty")}</th>
              <th scope="col" className="num">{tp("unitPrice")}</th>
              <th scope="col" className="num">{tp("net")}</th>
              <th scope="col" className="num">{tp("taxShort")}</th>
              <th scope="col" className="num">{t("orderPrice")}</th>
              <th scope="col" className="num">{tp("accepted")}</th>
              <th scope="col" className="num">{t("billedElsewhere")}</th>
              <th scope="col">{t("matchCol")}</th>
            </tr>
          </thead>
          <tbody>
            {bill.lines.map((l) => (
              <tr key={l.id}>
                <td data-label="#">{l.line_no}</td>
                <td data-label={tc("sku")}>
                  <SkuLink id={l.sku_id} code={l.sku_code} />
                  <span className="cell-meta">{l.sku_name}</span>
                </td>
                <td data-label={t("billQty")} className="num">
                  {qty(l.quantity)} {l.uom_code}
                </td>
                <td data-label={tp("unitPrice")} className="num">
                  {money(l.unit_price, bill.currency)}
                </td>
                <td data-label={tp("net")} className="num">
                  {money(l.net_amount, bill.currency)}
                </td>
                <td data-label={tp("taxShort")} className="num">
                  {money(l.tax_amount, bill.currency)}
                  <span className="cell-meta">
                    {l.tax_category} · {l.tax_rate} %
                  </span>
                </td>
                <td data-label={t("orderPrice")} className="num">
                  {l.order_price ? money(l.order_price, bill.currency) : "—"}
                </td>
                <td data-label={tp("accepted")} className="num">
                  {l.accepted_qty ? qty(l.accepted_qty) : "—"}
                </td>
                <td data-label={t("billedElsewhere")} className="num">
                  {l.billed_elsewhere_qty ? qty(l.billed_elsewhere_qty) : "—"}
                </td>
                <td data-label={t("matchCol")}>
                  {l.match_status === null ? "—" : l.issues.length === 0 ? <StatusCell status="matched" /> : (
                    <ul className="issue-list">
                      {l.issues.map((i) => (
                        <li key={i}>{t(`issues.${i}`)}</li>
                      ))}
                    </ul>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Totals subtotal={bill.subtotal} taxes={bill.taxes} taxTotal={bill.tax_total} total={bill.total} currency={bill.currency} />
      {bill.payments.length > 0 ? (
        <div className="table-scroll">
          <table className="data-table data-table-compact">
            <caption className="section-title">{t("payments")}</caption>
            <thead>
              <tr>
                <th scope="col">{tc("number")}</th>
                <th scope="col">{tpay("date")}</th>
                <th scope="col">{tpay("method")}</th>
                <th scope="col">{tpay("reference")}</th>
                <th scope="col" className="num">{tpay("amount")}</th>
              </tr>
            </thead>
            <tbody>
              {bill.payments.map((p, n) => (
                <tr key={`${p.id}-${n}`}>
                  <td>
                    <Link className="link code" href={`/app/payments/${p.id}`}>
                      {p.number}
                    </Link>
                  </td>
                  <td>{dates.date(p.payment_date)}</td>
                  <td>{tpay(`methods.${p.method}` as never)}</td>
                  <td className="code">{p.reference ?? "—"}</td>
                  <td className="num">{money(p.amount, bill.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      <HistoryList history={bill.history} />
    </DocFrame>
  );
}
