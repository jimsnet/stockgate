"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useId, useMemo, useState } from "react";
import { api, type Paged } from "@/lib/api";
import { amountInWords } from "@/lib/words";
import { formatAddress } from "../catalog/commercial";
import { useAction, useDates, useDocument, useLoad, useQty } from "../ops/data";
import { DocFrame } from "../ops/DocFrame";
import { DocList } from "../ops/DocList";
import { SkuLink } from "../ops/StockLinks";
import { ConfirmButton, ErrorBanner, Facts, Loading, Picker, StatusCell, supplierOption, type Option } from "../ops/ui";
import { QrSvg } from "../print/QrSvg";
import { EInvoicePanel } from "./EInvoice";
import { PartyBlock, PrintFrame, useCompany } from "./PrintDoc";
import { INVOICE_STATUSES, type InvoiceableDispatch, type SalesInvoice, type SalesInvoiceSummary } from "./types";
import { HistoryList, Person, ReasonButton, ReviewNote, Totals, useMoney } from "./ui";

const BASE = "commerce/v1/sales-invoices";
const OPEN = "commerce/v1/invoiceable-dispatches";
/** Order statuses with posted dispatches that may still need an invoice. */
const INVOICEABLE_ORDERS = new Set(["partially_dispatched", "dispatched", "invoiced", "closed"]);

export function SalesInvoicesList({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("commerce.inv");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  const money = useMoney();
  return (
    <>
      <DocList<SalesInvoiceSummary>
        resource={BASE}
        label={t("list")}
        statuses={[...INVOICE_STATUSES]}
        searchLabel={t("search")}
        empty={{ title: t("emptyTitle"), body: t("emptyBody") }}
        create={canWrite ? { href: "/app/sales-invoices/new", label: t("new") } : undefined}
        href={(r) => `/app/sales-invoices/${r.id}`}
        number={(r) => r.number ?? t("draftNumber")}
        columns={[
          { key: "number", label: tc("number"), render: (r) => r.number ?? <span className="cell-meta">{t("draftNumber")}</span> },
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
          { key: "facility", label: t("facility"), render: (r) => <span className="code">{r.facility_code}</span> },
          { key: "invoice_date", label: t("invoiceDate"), render: (r) => dates.date(r.invoice_date), filter: { kind: "date" } },
          { key: "total", label: t("total"), render: (r) => <span className="num">{money(r.total, r.currency)}</span>, filter: { kind: "number" } },
          { key: "outstanding", label: t("outstanding"), render: (r) => <span className="num">{money(r.outstanding, r.currency)}</span>, filter: { kind: "number" } },
          { key: "due", label: t("dueDate"), render: (r) => dates.date(r.due_date), filter: { kind: "date" } },
          { key: "einvoice", label: t("einvoice"), render: (r) => t(`einvoiceStatus.${r.einvoice_status}`), sort: false, filter: false },
        ]}
      />
      {canWrite ? <Exports /> : null}
    </>
  );
}

/** CSV downloads for the accountant: invoices, bills, payments and a GSTR-1-style summary. */
function Exports() {
  const t = useTranslations("commerce.inv.exports");
  const ids = { from: useId(), to: useId(), title: useId() };
  const today = new Date();
  const first = new Date(Date.UTC(today.getFullYear(), today.getMonth(), 1)).toISOString().slice(0, 10);
  const [from, setFrom] = useState(first);
  const [to, setTo] = useState(today.toISOString().slice(0, 10));
  const query = new URLSearchParams({ from, to }).toString();
  const files = ["invoices", "bills", "payments", "gstr1"] as const;
  return (
    <section className="doc-section" aria-labelledby={ids.title}>
      <h2 id={ids.title} className="section-title">
        {t("title")}
      </h2>
      <p className="field-hint">{t("hint")}</p>
      <div className="toolbar">
        <div className="field">
          <label htmlFor={ids.from} className="field-label">
            {t("from")}
          </label>
          <input id={ids.from} type="date" className="input" value={from} onChange={(e) => setFrom(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={ids.to} className="field-label">
            {t("to")}
          </label>
          <input id={ids.to} type="date" className="input" value={to} onChange={(e) => setTo(e.target.value)} />
        </div>
        {files.map((f) => (
          <a key={f} className="button button-secondary" href={`/bff/api/commerce/v1/exports/${f}.csv?${query}`} download>
            {t(f)}
          </a>
        ))}
      </div>
    </section>
  );
}

export function SalesInvoiceView({ id, customerId, dispatchId, canWrite }: { id: string; customerId: string | null; dispatchId: string | null; canWrite: boolean }) {
  const isNew = id === "new";
  const { data, setData, error, reload } = useDocument<SalesInvoice>(isNew ? null : `${BASE}/${id}`);
  if (isNew) return canWrite ? <InvoiceCreator customerId={customerId} dispatchId={dispatchId} /> : null;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  return <InvoiceDetail invoice={data} onChange={setData} canWrite={canWrite} />;
}

const orNull = (v: string) => (v.trim() === "" ? null : v.trim());

function InvoiceCreator({ customerId, dispatchId }: { customerId: string | null; dispatchId: string | null }) {
  const t = useTranslations("commerce.inv");
  const td = useTranslations("ops.doc");
  const qty = useQty();
  const dates = useDates();
  const money = useMoney();
  const router = useRouter();
  const ids = { date: useId(), due: useId(), notes: useId() };
  const [customer, setCustomer] = useState<Option | null>(customerId ? { id: customerId, label: "" } : null);
  const [chosen, setChosen] = useState<string[]>(dispatchId ? [dispatchId] : []);
  const [invoiceDate, setInvoiceDate] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [notes, setNotes] = useState("");
  const query = useMemo(() => ({ customer_id: customer?.id ?? "" }), [customer]);
  const { data: open, error } = useLoad<InvoiceableDispatch[]>(customer ? OPEN : null, query);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const picked = (open ?? []).filter((d) => chosen.includes(d.id));
  const facility = picked[0]?.facility_id ?? null;
  const currency = picked[0]?.currency ?? null;
  const shown = customer && open && !customer.label && open[0] ? { ...customer, label: open[0].customer_code, meta: open[0].customer_name } : customer;

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      const created = await api<SalesInvoice>(BASE, {
        method: "POST",
        body: { dispatch_ids: picked.map((d) => d.id), invoice_date: orNull(invoiceDate), due_date: orNull(dueDate), notes: orNull(notes) },
      });
      router.replace(`/app/sales-invoices/${created.id}`);
    } catch (failure) {
      setSaveError(failure);
    } finally {
      setSaving(false);
    }
  }

  const toggle = (id: string, on: boolean) => setChosen((c) => (on ? [...c, id] : c.filter((x) => x !== id)));
  return (
    <DocFrame back={{ href: "/app/sales-invoices", label: t("back") }} title={t("new")}>
      <form className="doc-form" onSubmit={(e) => void save(e)}>
        <ErrorBanner error={saveError ?? error} />
        <div className="form-grid">
          <Picker
            label={t("customer")}
            value={shown}
            required
            resource="catalog/v1/customers"
            toOption={supplierOption}
            onChange={(c) => {
              setCustomer(c);
              setChosen([]);
            }}
          />
          <div className="field">
            <label htmlFor={ids.date} className="field-label">
              {t("invoiceDate")}
            </label>
            <input id={ids.date} type="date" className="input" value={invoiceDate} onChange={(e) => setInvoiceDate(e.target.value)} />
            <p className="field-hint">{t("dateHint")}</p>
          </div>
          <div className="field">
            <label htmlFor={ids.due} className="field-label">
              {t("dueDate")}
            </label>
            <input id={ids.due} type="date" className="input" value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
            <p className="field-hint">{t("dueHint")}</p>
          </div>
          <div className="field field-row">
            <label htmlFor={ids.notes} className="field-label">
              {t("notes")}
            </label>
            <textarea id={ids.notes} className="input" rows={2} maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </div>
        </div>
        {customer && open === null && !error ? <Loading /> : null}
        {open && open.length === 0 ? <p className="field-hint">{t("nothingOpen")}</p> : null}
        {open && open.length > 0 ? (
          <div className="table-scroll">
            <table className="data-table">
              <caption className="section-title">{t("openDispatches")}</caption>
              <thead>
                <tr>
                  <th scope="col">
                    <span className="visually-hidden">{t("include")}</span>
                  </th>
                  <th scope="col">{t("dispatch")}</th>
                  <th scope="col">{t("order")}</th>
                  <th scope="col">{t("facility")}</th>
                  <th scope="col">{t("dispatchedAt")}</th>
                  <th scope="col">{t("toInvoice")}</th>
                </tr>
              </thead>
              <tbody>
                {open.map((d) => {
                  // one invoice covers one facility's registration and one currency
                  const other = (facility !== null && d.facility_id !== facility) || (currency !== null && d.currency !== currency);
                  return (
                    <tr key={d.id}>
                      <td>
                        <input
                          type="checkbox"
                          aria-label={t("includeDispatch", { number: d.number })}
                          checked={chosen.includes(d.id)}
                          disabled={other && !chosen.includes(d.id)}
                          title={other ? t("otherFacility") : undefined}
                          onChange={(e) => toggle(d.id, e.target.checked)}
                        />
                      </td>
                      <td data-label={t("dispatch")}>
                        <Link className="link code" href={`/app/dispatches/${d.id}`}>
                          {d.number}
                        </Link>
                      </td>
                      <td data-label={t("order")}>
                        <span className="code">{d.customer_order_number}</span>
                        {d.customer_ref ? <span className="cell-meta">{d.customer_ref}</span> : null}
                      </td>
                      <td data-label={t("facility")}>
                        <span className="code">{d.facility_code}</span>
                      </td>
                      <td data-label={t("dispatchedAt")}>{dates.date(d.dispatched_at)}</td>
                      <td data-label={t("toInvoice")}>
                        {d.lines.map((l) => (
                          <span key={l.order_line_id} className="cell-meta">
                            <span className="code">{l.sku_code}</span> × {qty(l.remaining)} {l.uom_code} @ {money(l.unit_price, d.currency)}
                          </span>
                        ))}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
        <p className="field-hint">{t("pricedHint")}</p>
        <div className="form-actions">
          <button type="submit" className="button button-primary" disabled={saving || picked.length === 0} aria-busy={saving || undefined}>
            {saving ? td("saving") : td("saveDraft")}
          </button>
        </div>
      </form>
    </DocFrame>
  );
}

function InvoiceActions({ invoice, onChange, canWrite }: { invoice: SalesInvoice; onChange: (i: SalesInvoice) => void; canWrite: boolean }) {
  const t = useTranslations("commerce.inv");
  const action = useAction<SalesInvoice>(onChange);
  const go = (name: string, body?: unknown) => action.run(name, `${BASE}/${invoice.id}/${name}`, body, invoice.version);
  const s = invoice.status;
  const label = invoice.number ?? t("draftNumber");
  const registered = invoice.einvoice_status === "pending" || invoice.einvoice_status === "registered";
  return (
    <>
      {s === "draft" && canWrite ? (
        <>
          <ConfirmButton
            label={t("refresh")}
            title={t("refreshTitle")}
            body={t("refreshBody")}
            className="button button-secondary"
            busy={action.busy === "refresh"}
            onConfirm={() =>
              action.run(
                "refresh",
                `${BASE}/${invoice.id}`,
                { dispatch_ids: invoice.dispatches.map((d) => d.id), invoice_date: invoice.invoice_date, due_date: invoice.due_date, notes: invoice.notes },
                invoice.version,
                "PUT",
              )
            }
          />
          <ConfirmButton label={t("issue")} title={t("issueTitle")} body={t("issueBody")} busy={action.busy === "issue"} onConfirm={() => go("issue")} />
        </>
      ) : null}
      {(s === "issued" || s === "partially_paid") && canWrite ? (
        <Link href={`/app/payments/new?direction=in&party=${invoice.customer_id}&document=${invoice.id}`} className="button button-primary">
          {t("receive")}
        </Link>
      ) : null}
      {s !== "draft" && s !== "cancelled" ? (
        <Link href={`/app/sales-invoices/${invoice.id}/print`} className="button button-secondary">
          {t("print")}
        </Link>
      ) : null}
      {(s === "draft" || s === "issued") && canWrite && Number(invoice.paid_amount) === 0 && !registered ? (
        <ReasonButton label={t("cancel")} title={t("cancelTitle", { number: label })} fieldLabel={t("reason")} danger busy={action.busy === "cancel"} onSubmit={(reason) => go("cancel", { reason })} />
      ) : null}
      {action.error ? (
        <div className="doc-actions-error">
          <ErrorBanner error={action.error} />
        </div>
      ) : null}
    </>
  );
}

function InvoiceDetail({ invoice, onChange, canWrite }: { invoice: SalesInvoice; onChange: (i: SalesInvoice) => void; canWrite: boolean }) {
  const t = useTranslations("commerce.inv");
  const tp = useTranslations("commerce.po");
  const tc = useTranslations("ops.cols");
  const tpay = useTranslations("commerce.payment");
  const qty = useQty();
  const dates = useDates();
  const money = useMoney();
  const c = invoice.currency;
  return (
    <DocFrame
      back={{ href: "/app/sales-invoices", label: t("back") }}
      title={invoice.number ?? t("draftNumber")}
      status={invoice.status}
      actions={<InvoiceActions invoice={invoice} onChange={onChange} canWrite={canWrite} />}
    >
      {invoice.review_note && invoice.status === "cancelled" ? <ReviewNote note={invoice.review_note} /> : null}
      {invoice.status === "draft" ? <p className="field-hint">{t("draftHint")}</p> : null}
      <Facts
        items={[
          [t("customer"), <span key="c"><span className="code">{invoice.customer_code}</span> · {invoice.customer_name}{invoice.customer.tax_id ? <span className="cell-meta">{invoice.customer.tax_id}</span> : null}</span>],
          [t("facility"), <span key="f"><span className="code">{invoice.facility_code}</span>{invoice.facility.tax_id ? <span className="cell-meta">{invoice.facility.tax_id}</span> : null}</span>],
          [
            t("orders"),
            <span key="o">
              {invoice.orders.map((o, n) => (
                <span key={o.id}>
                  {n > 0 ? ", " : null}
                  <Link className="link code" href={`/app/customer-orders/${o.id}`}>
                    {o.number}
                  </Link>
                  {o.customer_ref ? ` (${o.customer_ref})` : null}
                </span>
              ))}
            </span>,
          ],
          [
            t("dispatches"),
            <span key="d">
              {invoice.dispatches.map((d, n) => (
                <span key={d.id}>
                  {n > 0 ? ", " : null}
                  <Link className="link code" href={`/app/dispatches/${d.id}`}>
                    {d.number}
                  </Link>
                </span>
              ))}
            </span>,
          ],
          [t("invoiceDate"), dates.date(invoice.invoice_date)],
          [t("dueDate"), `${dates.date(invoice.due_date)} · ${tp("days", { days: invoice.payment_terms_days })}`],
          [t("place"), invoice.place ? `${t(`places.${invoice.place}`)}${invoice.supply_region ? ` · ${invoice.supply_region}` : ""}` : "—"],
          [tp("currency"), invoice.exchange_rate === "1" ? c : `${c} × ${invoice.exchange_rate}`],
          [t("einvoice"), <EInvoiceFact key="e" invoice={invoice} />],
          [t("issuedBy"), invoice.issued_by ? <span key="by"><Person id={invoice.issued_by} /> · {dates.dateTime(invoice.issued_at)}</span> : "—"],
          [t("paid"), money(invoice.paid_amount, c)],
          [t("outstanding"), money(invoice.outstanding, c)],
        ]}
      />
      <div className="table-scroll">
        <table className="data-table">
          <caption className="section-title">{t("lines")}</caption>
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">{tc("sku")}</th>
              <th scope="col">{t("dispatch")}</th>
              <th scope="col">{t("hsn")}</th>
              <th scope="col" className="num">{t("quantity")}</th>
              <th scope="col" className="num">{tp("unitPrice")}</th>
              <th scope="col" className="num">{tp("net")}</th>
              <th scope="col" className="num">{tp("taxShort")}</th>
            </tr>
          </thead>
          <tbody>
            {invoice.lines.map((l) => (
              <tr key={l.id}>
                <td data-label="#">{l.line_no}</td>
                <td data-label={tc("sku")}>
                  <SkuLink id={l.sku_id} code={l.sku_code} />
                  <span className="cell-meta">{l.sku_name}</span>
                </td>
                <td data-label={t("dispatch")}>
                  <span className="code">{l.dispatch_number}</span>
                  <span className="cell-meta">{l.customer_order_number}</span>
                </td>
                <td data-label={t("hsn")} className="code">
                  {l.hsn_code ?? "—"}
                </td>
                <td data-label={t("quantity")} className="num">
                  {qty(l.quantity)} {l.uom_code}
                </td>
                <td data-label={tp("unitPrice")} className="num">
                  {money(l.unit_price, c)}
                </td>
                <td data-label={tp("net")} className="num">
                  {money(l.net_amount, c)}
                </td>
                <td data-label={tp("taxShort")} className="num">
                  {money(l.tax_amount, c)}
                  <span className="cell-meta">
                    {l.tax_category} · {l.tax_rate} %
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <InvoiceTotals invoice={invoice} />
      <EInvoicePanel invoice={invoice} onChange={onChange} canWrite={canWrite} />
      {invoice.payments.length > 0 ? (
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
              {invoice.payments.map((p, n) => (
                <tr key={`${p.id}-${n}`}>
                  <td>
                    <Link className="link code" href={`/app/payments/${p.id}`}>
                      {p.number}
                    </Link>
                  </td>
                  <td>{dates.date(p.payment_date)}</td>
                  <td>{tpay(`methods.${p.method}` as never)}</td>
                  <td className="code">{p.reference ?? "—"}</td>
                  <td className="num">{money(p.amount, c)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      <HistoryList history={invoice.history} />
    </DocFrame>
  );
}

function EInvoiceFact({ invoice }: { invoice: SalesInvoice }) {
  const t = useTranslations("commerce.inv");
  return (
    <span>
      {t(`einvoiceStatus.${invoice.einvoice_status}`)}
      {invoice.irn ? <span className="cell-meta code">{invoice.irn}</span> : null}
      {invoice.einvoice_error ? <span className="cell-meta text-danger">{invoice.einvoice_error.detail ?? invoice.einvoice_error.code}</span> : null}
    </span>
  );
}

/** Totals with the rounding line tax invoices show. */
function InvoiceTotals({ invoice }: { invoice: SalesInvoice }) {
  const t = useTranslations("commerce.inv");
  const money = useMoney();
  return (
    <>
      <Totals subtotal={invoice.subtotal} taxes={invoice.taxes} taxTotal={invoice.tax_total} total={invoice.total} currency={invoice.currency} />
      {Number(invoice.round_off) !== 0 ? (
        <p className="field-hint totals-note">
          {t("roundOff")}: {money(invoice.round_off, invoice.currency)}
        </p>
      ) : null}
    </>
  );
}

/** The invoices of one customer order (on the order page), with a way to raise the next one. */
export function OrderInvoices({ order, canCreate }: { order: { id: string; status: string; customer_id: string }; canCreate: boolean }) {
  const t = useTranslations("commerce.inv");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  const money = useMoney();
  const query = useMemo(() => ({ customer_order_id: order.id, limit: 100 }), [order.id]);
  const shown = INVOICEABLE_ORDERS.has(order.status);
  const { data } = useLoad<Paged<SalesInvoiceSummary>>(shown ? BASE : null, query);
  const rows = data?.items ?? [];
  const open = order.status === "partially_dispatched" || order.status === "dispatched";
  if (!shown || (rows.length === 0 && !(open && canCreate))) return null;
  return (
    <section className="doc-section" aria-label={t("ofOrder")}>
      <div className="toolbar">
        <h3 className="section-title">{t("ofOrder")}</h3>
        <div className="toolbar-spacer" />
        {open && canCreate ? (
          <Link href={`/app/sales-invoices/new?customer=${order.customer_id}`} className="button button-primary button-small">
            {t("new")}
          </Link>
        ) : null}
      </div>
      {rows.length > 0 ? (
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">{tc("number")}</th>
              <th scope="col">{tc("status")}</th>
              <th scope="col">{t("invoiceDate")}</th>
              <th scope="col" className="num">{t("total")}</th>
              <th scope="col" className="num">{t("outstanding")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td data-label={tc("number")}>
                  <Link href={`/app/sales-invoices/${r.id}`} className="link code">
                    {r.number ?? t("draftNumber")}
                  </Link>
                </td>
                <td data-label={tc("status")}>
                  <StatusCell status={r.status} />
                </td>
                <td data-label={t("invoiceDate")}>{dates.date(r.invoice_date)}</td>
                <td data-label={t("total")} className="num">
                  {money(r.total, r.currency)}
                </td>
                <td data-label={t("outstanding")} className="num">
                  {money(r.outstanding, r.currency)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="field-hint">{t("noneYet")}</p>
      )}
    </section>
  );
}

/** Rate-wise tax split, as GST invoices print it under the lines. */
function taxSplit(invoice: SalesInvoice) {
  const rows = new Map<string, { rate: string; taxable: number; parts: Map<string, number> }>();
  for (const l of invoice.lines) {
    const row = rows.get(l.tax_rate) ?? { rate: l.tax_rate, taxable: 0, parts: new Map<string, number>() };
    row.taxable += Number(l.net_amount);
    for (const p of l.taxes) row.parts.set(p.code, (row.parts.get(p.code) ?? 0) + Number(p.amount));
    rows.set(l.tax_rate, row);
  }
  const codes = [...new Set(invoice.lines.flatMap((l) => l.taxes.map((p) => p.code)))];
  return { rows: [...rows.values()], codes };
}

export function SalesInvoicePrint({ id }: { id: string }) {
  const t = useTranslations("commerce.inv");
  const tp = useTranslations("commerce.print");
  const { data: invoice, error, reload } = useLoad<SalesInvoice>(`${BASE}/${id}`);
  const company = useCompany();
  const dates = useDates();
  const qty = useQty();
  const money = useMoney();
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!invoice) return <Loading />;
  const c = invoice.currency;
  const seller = company?.legal_name ?? company?.company_name ?? invoice.facility.name;
  const split = taxSplit(invoice);
  const shipping = invoice.customer.shipping_address;
  const transport = invoice.dispatches.find((d) => d.transport?.vehicle_number)?.transport ?? null;
  const label = invoice.number ?? t("draftNumber");
  return (
    <PrintFrame back={{ href: `/app/sales-invoices/${invoice.id}`, label }} title={label}>
      <header className="print-head">
        <div>
          <p className="print-company">{seller}</p>
          <h2 className="print-title">{invoice.status === "draft" ? t("draftTitle") : tp("taxInvoice")}</h2>
          {invoice.facility.tax_id ? (
            <p>
              {tp("taxId")}: <span className="code">{invoice.facility.tax_id}</span>
            </p>
          ) : null}
        </div>
        <dl className="print-meta">
          <div>
            <dt>{tp("number")}</dt>
            <dd className="code">{label}</dd>
          </div>
          <div>
            <dt>{t("invoiceDate")}</dt>
            <dd>{dates.date(invoice.invoice_date)}</dd>
          </div>
          <div>
            <dt>{t("dueDate")}</dt>
            <dd>{dates.date(invoice.due_date)}</dd>
          </div>
          <div>
            <dt>{t("place")}</dt>
            <dd>{invoice.supply_region ?? "—"}</dd>
          </div>
          <div>
            <dt>{t("orders")}</dt>
            <dd>{invoice.orders.map((o) => (o.customer_ref ? `${o.number} (${o.customer_ref})` : o.number)).join(", ")}</dd>
          </div>
          <div>
            <dt>{t("dispatches")}</dt>
            <dd>{invoice.dispatches.map((d) => d.number).join(", ")}</dd>
          </div>
          {transport?.vehicle_number ? (
            <div>
              <dt>{tp("vehicle")}</dt>
              <dd className="code">{transport.vehicle_number}</dd>
            </div>
          ) : null}
        </dl>
        {invoice.signed_qr ? (
          <div className="print-qr">
            <QrSvg value={invoice.signed_qr} label={t("qrLabel")} />
          </div>
        ) : null}
      </header>
      {invoice.irn ? (
        <p className="print-note">
          {t("irn")}: <span className="code">{invoice.irn}</span>
          {invoice.ack_no ? ` · ${t("ackNo")}: ${invoice.ack_no}` : ""}
          {invoice.ack_date ? ` · ${dates.dateTime(invoice.ack_date)}` : ""}
        </p>
      ) : null}
      <div className="print-parties">
        <PartyBlock heading={tp("from")} party={{ name: seller === invoice.facility.name ? seller : `${seller} — ${invoice.facility.name}`, tax_id: invoice.facility.tax_id }} address={invoice.facility.address} taxLabel={tp("taxId")} />
        <PartyBlock heading={tp("billTo")} party={invoice.customer} address={invoice.customer.address} taxLabel={tp("taxId")} />
        {shipping && formatAddress(shipping) !== formatAddress(invoice.customer.address) ? (
          <PartyBlock heading={tp("shipTo")} party={{ name: invoice.customer.name, tax_id: null }} address={shipping} taxLabel={tp("taxId")} />
        ) : null}
      </div>
      <table className="print-table">
        <thead>
          <tr>
            <th>#</th>
            <th>{tp("item")}</th>
            <th>{tp("hsn")}</th>
            <th className="num">{tp("quantity")}</th>
            <th className="num">{tp("rate")}</th>
            <th className="num">{tp("taxable")}</th>
            <th className="num">{tp("taxRate")}</th>
            <th className="num">{tp("tax")}</th>
          </tr>
        </thead>
        <tbody>
          {invoice.lines.map((l) => (
            <tr key={l.id}>
              <td>{l.line_no}</td>
              <td>
                <span className="code">{l.sku_code}</span> {l.sku_name}
                {l.description ? <div className="print-note">{l.description}</div> : null}
              </td>
              <td className="code">{l.hsn_code ?? ""}</td>
              <td className="num">
                {qty(l.quantity)} {l.uom_code}
              </td>
              <td className="num">{money(l.unit_price, c)}</td>
              <td className="num">{money(l.net_amount, c)}</td>
              <td className="num">{l.tax_rate} %</td>
              <td className="num">{money(l.tax_amount, c)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <table className="print-table">
        <caption className="print-label">{t("taxSplit")}</caption>
        <thead>
          <tr>
            <th className="num">{tp("taxRate")}</th>
            <th className="num">{tp("taxable")}</th>
            {split.codes.map((code) => (
              <th key={code} className="num">
                {code}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {split.rows.map((r) => (
            <tr key={r.rate}>
              <td className="num">{r.rate} %</td>
              <td className="num">{money(r.taxable, c)}</td>
              {split.codes.map((code) => (
                <td key={code} className="num">
                  {money(r.parts.get(code) ?? 0, c)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="print-totals">
        <InvoiceTotals invoice={invoice} />
      </div>
      <p className="print-words">
        <span className="print-label">{t("inWords")}</span> {amountInWords(invoice.total, c)}
      </p>
      {invoice.notes ? <p className="print-note">{invoice.notes}</p> : null}
      <footer className="print-sign">
        <p>{tp("authorised", { name: seller })}</p>
        <p className="print-sign-line">{tp("signatory")}</p>
      </footer>
    </PrintFrame>
  );
}
