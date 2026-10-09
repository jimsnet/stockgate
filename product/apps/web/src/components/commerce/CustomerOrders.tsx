"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useId, useMemo, useState } from "react";
import { api, type Paged } from "@/lib/api";
import { useTaxOptions } from "../catalog/commercial";
import { editableQty, useAction, useDates, useDocument, useLoad, useOpsError, useQty } from "../ops/data";
import { DocFrame } from "../ops/DocFrame";
import { DocList } from "../ops/DocList";
import { LineEditor, newLine, type LineBase } from "../ops/LineEditor";
import { SkuLink } from "../ops/StockLinks";
import { ConfirmButton, ErrorBanner, Facts, facilityOption, Loading, Picker, StatusCell, supplierOption, type Option } from "../ops/ui";
import { useCompany } from "./PrintDoc";
import { SO_STATUSES, type CommerceSettings, type CustomerOrder, type CustomerOrderSummary, type FulfilmentMode, type OrderStock, type SubAssembly } from "./types";
import { OrderDispatches } from "./Dispatches";
import { OrderInvoices } from "./SalesInvoices";
import { HistoryList, LineDate, LineInput, LineSelect, Person, ReasonButton, ReviewNote, Totals, useMoney } from "./ui";

const BASE = "commerce/v1/customer-orders";
const STOCK = "workflow/v1/customer-orders";
const QTY = /^\d{1,12}(\.\d{1,6})?$/;
const PRICE = /^\d{1,14}(\.\d{1,4})?$/;
const RATE = /^\d{1,12}(\.\d{1,6})?$/;
const HANDED_OVER = new Set(["in_progress", "ready", "partially_dispatched", "dispatched"]);
const CANCELLABLE = new Set(["draft", "submitted", "confirmed", "in_progress", "ready"]);

export function CustomerOrdersList({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("commerce.so");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  const money = useMoney();
  return (
    <DocList<CustomerOrderSummary>
      resource={BASE}
      label={t("list")}
      statuses={[...SO_STATUSES]}
      searchLabel={t("search")}
      empty={{ title: t("emptyTitle"), body: t("emptyBody") }}
      create={canWrite ? { href: "/app/customer-orders/new", label: t("new") } : undefined}
      href={(r) => `/app/customer-orders/${r.id}`}
      number={(r) => r.number}
      columns={[
        { key: "number", label: tc("number"), render: (r) => r.number },
        { key: "status", label: tc("status"), render: (r) => <StatusCell status={r.status} /> },
        {
          key: "customer",
          label: t("customer"),
          render: (r) => (
            <>
              <span className="code">{r.customer_code}</span>
              <span className="cell-meta">{r.customer_name}</span>
            </>
          ),
        },
        { key: "reference", label: t("customerRef"), render: (r) => r.customer_ref ?? "—" },
        { key: "facility", label: tc("facility"), render: (r) => <span className="code">{r.facility_code}</span> },
        { key: "total", label: t("total"), render: (r) => <span className="num">{money(r.total, r.currency)}</span>, filter: { kind: "number" } },
        { key: "order_date", label: t("orderDate"), render: (r) => dates.date(r.order_date), filter: { kind: "date" } },
        { key: "due", label: t("dueDate"), render: (r) => dates.date(r.due_date), filter: { kind: "date" } },
      ]}
    />
  );
}

interface LineDraft extends LineBase {
  mode: FulfilmentMode;
  unit_price: string;
  tax_category: string;
  due_date: string;
  description: string;
}

interface Draft {
  customer: Option | null;
  facility: Option | null;
  currency: string;
  exchange_rate: string;
  order_date: string;
  due_date: string;
  payment_terms_days: string;
  customer_ref: string;
  notes: string;
  lines: LineDraft[];
}

const blankLine = () => newLine<LineDraft>({ mode: "from_stock", unit_price: "", tax_category: "", due_date: "", description: "" });

const EMPTY: Draft = {
  customer: null,
  facility: null,
  currency: "",
  exchange_rate: "",
  order_date: "",
  due_date: "",
  payment_terms_days: "",
  customer_ref: "",
  notes: "",
  lines: [],
};

const toDraft = (so: CustomerOrder): Draft => ({
  customer: { id: so.customer_id, label: so.customer_code, meta: so.customer_name },
  facility: { id: so.facility_id, label: so.facility_code, meta: so.facility.name },
  currency: so.currency,
  exchange_rate: so.exchange_rate === "1" ? "" : so.exchange_rate,
  order_date: so.order_date,
  due_date: so.due_date ?? "",
  payment_terms_days: String(so.payment_terms_days),
  customer_ref: so.customer_ref ?? "",
  notes: so.notes ?? "",
  lines: so.lines.map((l) => ({
    key: l.id,
    sku: { id: l.sku_id, label: l.sku_code, meta: l.sku_name },
    info: null,
    quantity: editableQty(l.quantity),
    mode: l.mode,
    unit_price: editableQty(l.unit_price),
    tax_category: l.tax_category ?? "",
    due_date: l.due_date && l.due_date !== so.due_date ? l.due_date : "",
    description: l.description ?? "",
  })),
});

const orNull = (v: string) => (v.trim() === "" ? null : v.trim());

const toBody = (d: Draft) => ({
  customer_id: d.customer?.id,
  facility_id: d.facility?.id,
  currency: orNull(d.currency.toUpperCase()),
  exchange_rate: orNull(d.exchange_rate),
  order_date: orNull(d.order_date),
  due_date: orNull(d.due_date),
  payment_terms_days: d.payment_terms_days.trim() === "" ? null : Number(d.payment_terms_days),
  customer_ref: orNull(d.customer_ref),
  notes: orNull(d.notes),
  lines: d.lines.map((l) => ({
    sku_id: l.sku?.id,
    mode: l.mode,
    quantity: l.quantity.trim(),
    unit_price: orNull(l.unit_price),
    tax_category: orNull(l.tax_category),
    due_date: orNull(l.due_date),
    description: orNull(l.description),
  })),
});

const lineInvalid = (l: LineDraft) => !l.sku || !QTY.test(l.quantity.trim()) || Number(l.quantity) <= 0 || (l.unit_price.trim() !== "" && !PRICE.test(l.unit_price.trim()));

interface ViewProps {
  id: string;
  userId: string;
  canWrite: boolean;
  canApprove: boolean;
  canOperate: boolean;
  canInvoice: boolean;
}

export function CustomerOrderView({ id, userId, canWrite, canApprove, canOperate, canInvoice }: ViewProps) {
  const isNew = id === "new";
  const { data, setData, error, reload } = useDocument<CustomerOrder>(isNew ? null : `${BASE}/${id}`);
  const { data: settings } = useLoad<CommerceSettings>("commerce/v1/settings");
  if (isNew) return <CustomerOrderEditor order={null} onSaved={() => undefined} actions={null} />;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const actions = <OrderActions order={data} onChange={setData} userId={userId} canWrite={canWrite} canApprove={canApprove} settings={settings} />;
  if (data.status === "draft" && canWrite) return <CustomerOrderEditor order={data} onSaved={setData} actions={actions} />;
  return <CustomerOrderDetail order={data} actions={actions} onRefresh={reload} canOperate={canOperate} canInvoice={canInvoice} />;
}

function OrderActions({
  order,
  onChange,
  userId,
  canWrite,
  canApprove,
  settings,
}: {
  order: CustomerOrder;
  onChange: (so: CustomerOrder) => void;
  userId: string;
  canWrite: boolean;
  canApprove: boolean;
  settings: CommerceSettings | null;
}) {
  const t = useTranslations("commerce.so");
  const action = useAction<CustomerOrder>(onChange);
  const go = (name: string, body?: unknown) => action.run(name, `${BASE}/${order.id}/${name}`, body, order.version);
  const s = order.status;
  const own = order.created_by === userId && settings !== null && !settings.allow_self_approval;
  const dispatched = order.lines.some((l) => Number(l.dispatched_qty) > 0);
  return (
    <>
      {s === "draft" && canWrite ? (
        <ConfirmButton
          label={t("confirm")}
          title={t("confirmTitle", { number: order.number })}
          body={t("confirmBody")}
          disabled={order.line_count === 0}
          busy={action.busy === "confirm"}
          onConfirm={() => go("confirm")}
        />
      ) : null}
      {s === "submitted" && canApprove ? (
        <>
          <ConfirmButton
            label={t("approve")}
            title={t("approveTitle", { number: order.number })}
            body={own ? t("ownOrder") : order.approval_reasons.includes("credit_limit") ? t("approveCreditBody") : t("approveBody")}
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
      {s === "confirmed" && canWrite ? (
        <ConfirmButton
          label={t("start")}
          title={t("startTitle", { number: order.number })}
          body={t("startBody")}
          busy={action.busy === "start"}
          onConfirm={() => go("start")}
        />
      ) : null}
      {CANCELLABLE.has(s) && canWrite && !dispatched ? (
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

function CustomerOrderEditor({ order, onSaved, actions }: { order: CustomerOrder | null; onSaved: (so: CustomerOrder) => void; actions: React.ReactNode }) {
  const t = useTranslations("commerce.so");
  const tp = useTranslations("commerce.po");
  const td = useTranslations("ops.doc");
  const router = useRouter();
  const tax = useTaxOptions();
  const money = useMoney();
  const ids = { currency: useId(), rate: useId(), orderDate: useId(), due: useId(), terms: useId(), ref: useId(), notes: useId() };
  const initial = useMemo<Draft>(() => (order ? toDraft(order) : { ...EMPTY, lines: [blankLine()] }), [order]);
  const [draft, setDraft] = useState<Draft | null>(null);
  const current = draft ?? initial;
  const update = (patch: Partial<Draft>) => setDraft((d) => ({ ...(d ?? initial), ...patch }));
  const setLines = (apply: (lines: LineDraft[]) => LineDraft[]) => setDraft((d) => ({ ...(d ?? initial), lines: apply((d ?? initial).lines) }));
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const dirty = order === null || JSON.stringify(toBody(current)) !== JSON.stringify(toBody(initial));
  const invalid =
    !current.customer ||
    !current.facility ||
    current.lines.some(lineInvalid) ||
    (current.exchange_rate.trim() !== "" && !RATE.test(current.exchange_rate.trim()));
  const modes = [
    { value: "from_stock", label: t("modes.from_stock") },
    { value: "make", label: t("modes.make") },
  ];

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      if (order === null) {
        const created = await api<CustomerOrder>(BASE, { method: "POST", body: toBody(current) });
        router.replace(`/app/customer-orders/${created.id}`);
      } else {
        onSaved(await api<CustomerOrder>(`${BASE}/${order.id}`, { method: "PUT", body: toBody(current), version: order.version }));
        setDraft(null);
      }
    } catch (failure) {
      setSaveError(failure);
    } finally {
      setSaving(false);
    }
  }

  return (
    <DocFrame back={{ href: "/app/customer-orders", label: t("back") }} title={order?.number ?? t("new")} status={order?.status} actions={dirty ? null : actions}>
      {order?.review_note ? <ReviewNote note={order.review_note} /> : null}
      {dirty && order ? <p className="field-hint">{td("saveFirst")}</p> : null}
      <form className="doc-form" onSubmit={(e) => void save(e)}>
        <ErrorBanner error={saveError} />
        <div className="form-grid">
          <Picker label={t("customer")} value={current.customer} required resource="catalog/v1/customers" toOption={supplierOption} onChange={(customer) => update({ customer })} />
          <Picker label={t("facility")} hint={t("facilityHint")} value={current.facility} required resource="catalog/v1/facilities" toOption={facilityOption} onChange={(facility) => update({ facility })} />
          <div className="field">
            <label htmlFor={ids.orderDate} className="field-label">
              {t("orderDate")}
            </label>
            <input id={ids.orderDate} type="date" className="input" value={current.order_date} onChange={(e) => update({ order_date: e.target.value })} />
            <p className="field-hint">{tp("orderDateHint")}</p>
          </div>
          <div className="field">
            <label htmlFor={ids.due} className="field-label">
              {t("dueDate")}
            </label>
            <input id={ids.due} type="date" className="input" value={current.due_date} onChange={(e) => update({ due_date: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor={ids.currency} className="field-label">
              {tp("currency")}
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
              {tp("exchangeRate")}
            </label>
            <input id={ids.rate} className="input" inputMode="decimal" value={current.exchange_rate} onChange={(e) => update({ exchange_rate: e.target.value })} aria-describedby={`${ids.rate}-hint`} />
            <p id={`${ids.rate}-hint`} className="field-hint">
              {tp("exchangeRateHint")}
            </p>
          </div>
          <div className="field">
            <label htmlFor={ids.terms} className="field-label">
              {tp("paymentTerms")}
            </label>
            <input id={ids.terms} type="number" min={0} max={365} className="input" placeholder={t("termsDefault")} value={current.payment_terms_days} onChange={(e) => update({ payment_terms_days: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor={ids.ref} className="field-label">
              {t("customerRef")}
            </label>
            <input id={ids.ref} className="input" maxLength={200} value={current.customer_ref} onChange={(e) => update({ customer_ref: e.target.value })} />
          </div>
          <div className="field field-row">
            <label htmlFor={ids.notes} className="field-label">
              {tp("notes")}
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
                <LineSelect label={t("mode")} value={l.mode} options={modes} onChange={(mode) => set({ mode: mode as FulfilmentMode })} />
                <LineInput label={tp("unitPrice")} value={l.unit_price} placeholder={t("priceDefault")} invalid={l.unit_price !== "" && !PRICE.test(l.unit_price.trim())} onChange={(unit_price) => set({ unit_price })} />
                <LineSelect label={tp("taxCategory")} value={l.tax_category} emptyLabel={tp("categoryDefault")} options={tax.categories} onChange={(tax_category) => set({ tax_category })} />
                <LineDate label={t("dueDate")} value={l.due_date} onChange={(due_date) => set({ due_date })} />
                {saved && order ? (
                  <p className="field-hint line-span-2">
                    {tp("savedAmount", { net: money(saved.net_amount, order.currency), tax: money(saved.tax_amount, order.currency) })}
                  </p>
                ) : null}
              </>
            );
          }}
        />

        {order && !dirty ? <Totals subtotal={order.subtotal} taxes={order.taxes} taxTotal={order.tax_total} total={order.total} currency={order.currency} /> : null}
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

function CustomerOrderDetail({ order, actions, onRefresh, canOperate, canInvoice }: { order: CustomerOrder; actions: React.ReactNode; onRefresh: () => void; canOperate: boolean; canInvoice: boolean }) {
  const t = useTranslations("commerce.so");
  const tp = useTranslations("commerce.po");
  const tc = useTranslations("ops.cols");
  const ts = useTranslations("ops.status");
  const qty = useQty();
  const dates = useDates();
  const money = useMoney();
  const explain = useOpsError();
  const handedOver = HANDED_OVER.has(order.status);
  return (
    <DocFrame back={{ href: "/app/customer-orders", label: t("back") }} title={order.number} status={order.status} actions={actions}>
      {order.review_note && order.status !== "draft" ? <ReviewNote note={order.review_note} /> : null}
      {order.status === "submitted" ? (
        <p className="banner banner-warning" role="note">
          {order.approval_reasons.map((r) => t(`reasons.${r}`)).join(" ")}
        </p>
      ) : null}
      <Facts
        items={[
          [t("customer"), <span key="c"><span className="code">{order.customer_code}</span> · {order.customer_name}</span>],
          [t("facility"), <span key="f" className="code">{order.facility_code}</span>],
          [t("orderDate"), dates.date(order.order_date)],
          [t("dueDate"), dates.date(order.due_date)],
          [tp("currency"), order.exchange_rate === "1" ? order.currency : `${order.currency} × ${order.exchange_rate}`],
          [tp("paymentTerms"), tp("days", { days: order.payment_terms_days })],
          [tp("place"), order.place ? tp(`places.${order.place}`) : "—"],
          [t("customerRef"), order.customer_ref ?? "—"],
          [t("credit"), order.credit ? <CreditFact key="credit" order={order} /> : "—"],
          [tp("approvedBy"), order.approved_by ? <span key="a"><Person id={order.approved_by} /> · {dates.dateTime(order.approved_at)}</span> : "—"],
          [tp("notes"), order.notes ?? "—"],
        ]}
      />
      {handedOver ? <StockPanel order={order} onRefresh={onRefresh} canOperate={canOperate} /> : null}
      <div className="table-scroll">
        <table className="data-table">
          <caption className="section-title">{tp("lines")}</caption>
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">{tc("sku")}</th>
              <th scope="col">{t("mode")}</th>
              <th scope="col" className="num">{t("ordered")}</th>
              <th scope="col" className="num">{tp("unitPrice")}</th>
              <th scope="col" className="num">{tp("net")}</th>
              <th scope="col" className="num">{tp("taxShort")}</th>
              <th scope="col" className="num">{t("available")}</th>
              <th scope="col" className="num">{t("dispatched")}</th>
              <th scope="col">{t("production")}</th>
            </tr>
          </thead>
          <tbody>
            {order.lines.map((l) => (
              <tr key={l.id}>
                <td data-label="#">{l.line_no}</td>
                <td data-label={tc("sku")}>
                  <SkuLink id={l.sku_id} code={l.sku_code} />
                  <span className="cell-meta">{l.sku_name}</span>
                  {l.due_date ? <span className="cell-meta">{dates.date(l.due_date)}</span> : null}
                </td>
                <td data-label={t("mode")}>{t(`modes.${l.mode}`)}</td>
                <td data-label={t("ordered")} className="num">
                  {qty(l.quantity)} {l.uom_code}
                </td>
                <td data-label={tp("unitPrice")} className="num">
                  {money(l.unit_price, order.currency)}
                </td>
                <td data-label={tp("net")} className="num">
                  {money(l.net_amount, order.currency)}
                </td>
                <td data-label={tp("taxShort")} className="num">
                  {money(l.tax_amount, order.currency)}
                  <span className="cell-meta">
                    {l.tax_category} · {l.tax_rate} %
                  </span>
                </td>
                <td data-label={t("available")} className="num">
                  {qty(l.available_qty)}
                  {handedOver ? <span className="cell-meta">{l.mode === "make" ? t("madeOf", { quantity: qty(l.made_qty) }) : t("reservedOf", { quantity: qty(l.reserved_qty) })}</span> : null}
                </td>
                <td data-label={t("dispatched")} className="num">
                  {qty(l.dispatched_qty)}
                </td>
                <td data-label={t("production")}>
                  {l.production.length === 0 ? "—" : null}
                  {l.production.map((p) => (
                    <span key={p.id} className="cell-meta">
                      <Link href={`/app/consumption/${p.id}`}>{p.number}</Link> · {ts.has(p.status as never) ? ts(p.status as never) : p.status}
                      {p.sku_id !== l.sku_id ? ` · ${t("subAssembly")}` : null}
                    </span>
                  ))}
                  {l.problem ? <span className="cell-meta text-danger">{explain(l.problem)}</span> : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {handedOver ? <SubAssemblies order={order} onRaised={onRefresh} canOperate={canOperate} /> : null}
      {handedOver || order.status === "invoiced" || order.status === "closed" ? <OrderDispatches orderId={order.id} orderStatus={order.status} canCreate={canOperate} /> : null}
      <OrderInvoices order={order} canCreate={canInvoice} />
      <Totals subtotal={order.subtotal} taxes={order.taxes} taxTotal={order.tax_total} total={order.total} currency={order.currency} />
      <HistoryList history={order.history} />
    </DocFrame>
  );
}

function CreditFact({ order }: { order: CustomerOrder }) {
  const t = useTranslations("commerce.so");
  const money = useMoney();
  const base = useCompany()?.base_currency ?? order.currency;
  const credit = order.credit;
  if (!credit) return null;
  if (credit.limit === null) return <>{t("noLimit")}</>;
  return (
    <span className={credit.over ? "text-danger" : undefined}>
      {t("creditLine", { exposure: money(credit.exposure, base), order: money(credit.order, base), limit: money(credit.limit, base) })}
    </span>
  );
}

/** Workflow's side: is it still reserving, did inventory refuse, retry. Polls briefly after the order starts. */
function StockPanel({ order, onRefresh, canOperate }: { order: CustomerOrder; onRefresh: () => void; canOperate: boolean }) {
  const t = useTranslations("commerce.so");
  const explain = useOpsError();
  const { data: stock, setData, reload, error } = useDocument<OrderStock>(`${STOCK}/${order.id}`);
  const action = useAction<OrderStock>(setData);
  const [lastStatus, setLastStatus] = useState<string | null>(null);
  const started = order.started_at ? Date.parse(order.started_at) : 0;
  useEffect(() => {
    if (stock && lastStatus !== null && lastStatus !== stock.status && stock.status === "idle") onRefresh();
    if (stock) setLastStatus(stock.status);
  }, [stock, lastStatus, onRefresh]);
  useEffect(() => {
    if (stock || Date.now() - started > 60_000) return;
    const timer = setTimeout(reload, 1500);
    return () => clearTimeout(timer);
  }, [stock, error, started, reload]);
  useEffect(() => {
    if (order.status !== "in_progress" || Date.now() - started > 30_000) return;
    const timer = setTimeout(onRefresh, 2000);
    return () => clearTimeout(timer);
  }, [order, started, onRefresh]);
  const hasStockLines = order.lines.some((l) => l.mode === "from_stock" && Number(l.reserved_qty) + Number(l.dispatched_qty) < Number(l.quantity));
  if (!stock) return null;
  return (
    <div className="stock-panel">
      {stock.status !== "idle" ? <p className="banner banner-info" role="status">{t(`stock.${stock.status}`)}</p> : null}
      {order.workflow_error && stock.status === "idle" ? (
        <div className="banner banner-warning" role="alert">
          <strong>{t("stock.refused")}</strong> {explain(order.workflow_error)}
          {canOperate && hasStockLines ? (
            <button type="button" className="button button-secondary" disabled={action.busy !== null} onClick={() => void action.run("reserve", `${STOCK}/${order.id}/reserve`, {}, stock.version)}>
              {t("stock.retry")}
            </button>
          ) : null}
        </div>
      ) : null}
      {action.error ? <ErrorBanner error={action.error} /> : null}
    </div>
  );
}

interface Shortage extends SubAssembly {
  available: number;
  short: number;
}

/** Semi-finished products the order's waiting production needs, against free stock; raise what is short. */
function SubAssemblies({ order, onRaised, canOperate }: { order: CustomerOrder; onRaised: () => void; canOperate: boolean }) {
  const t = useTranslations("commerce.so");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  const id = useId();
  const { data, reload, error } = useLoad<SubAssembly[]>(`${STOCK}/${order.id}/sub-assemblies`);
  const [rows, setRows] = useState<Shortage[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [raiseError, setRaiseError] = useState<unknown>(null);
  const production = JSON.stringify(order.lines.map((l) => l.production));
  useEffect(() => reload(), [production, reload]);
  useEffect(() => {
    if (!data) return;
    let cancelled = false;
    void Promise.all(
      data.map(async (s) => {
        const page = await api<Paged<{ available: string }>>("inventory/v1/balances", { query: { sku_id: s.sku_id, facility_id: [order.facility_id], limit: 200 } });
        const available = page.items.reduce((sum, b) => sum + Number(b.available), 0);
        const short = Math.max(Number(s.required) - available - (Number(s.raised) - Number(s.made)), 0);
        return { ...s, available, short };
      }),
    )
      .then((result) => (cancelled ? undefined : setRows(result)))
      .catch(setRaiseError);
    return () => {
      cancelled = true;
    };
  }, [data, order.facility_id]);
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!rows || rows.length === 0) return null;
  const missing = rows.filter((r) => r.short > 0);

  async function raise() {
    setBusy(true);
    setRaiseError(null);
    try {
      const items = missing.map((r) => ({ line_id: r.line_id, sku_id: r.sku_id, quantity: String(Number(r.short.toFixed(6))) }));
      await api(`${STOCK}/${order.id}/sub-assemblies`, { method: "POST", body: { items } });
      reload();
      onRaised();
    } catch (failure) {
      setRaiseError(failure);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby={id} className="sub-assemblies">
      <h3 id={id} className="section-title">
        {t("subAssemblies")}
      </h3>
      <p className="field-hint">{t("subAssembliesHint")}</p>
      <ErrorBanner error={raiseError} />
      <div className="table-scroll">
        <table className="data-table data-table-compact">
          <thead>
            <tr>
              <th scope="col">{t("forLine")}</th>
              <th scope="col">{tc("sku")}</th>
              <th scope="col" className="num">{t("required")}</th>
              <th scope="col" className="num">{t("freeStock")}</th>
              <th scope="col" className="num">{t("inProduction")}</th>
              <th scope="col" className="num">{t("short")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.line_id}-${r.sku_id}`}>
                <td data-label={t("forLine")}>
                  {r.line_no} · <span className="code">{r.for_sku_code}</span>
                </td>
                <td data-label={tc("sku")}>
                  <SkuLink id={r.sku_id} code={r.sku_code} />
                </td>
                <td data-label={t("required")} className="num">
                  {qty(r.required)} {r.uom_code}
                </td>
                <td data-label={t("freeStock")} className="num">
                  {qty(r.available)}
                </td>
                <td data-label={t("inProduction")} className="num">
                  {qty(Number(r.raised) - Number(r.made))}
                </td>
                <td data-label={t("short")} className={`num${r.short > 0 ? " text-danger" : ""}`}>
                  {qty(r.short)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {canOperate && missing.length > 0 ? (
        <button type="button" className="button button-primary" disabled={busy} aria-busy={busy || undefined} onClick={() => void raise()}>
          {t("raiseMissing", { count: missing.length })}
        </button>
      ) : null}
    </section>
  );
}
