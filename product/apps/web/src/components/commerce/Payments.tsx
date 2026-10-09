"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useId, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { useAction, useDates, useDocument, useLoad } from "../ops/data";
import { DocFrame } from "../ops/DocFrame";
import { DocList } from "../ops/DocList";
import { ErrorBanner, Facts, Loading, Picker, StatusCell, supplierOption, type Option } from "../ops/ui";
import { useCompany } from "./PrintDoc";
import { PAYMENT_METHODS, type AgeingRow, type BillSummary, type OpenDocument, type Payment, type PaymentDirection, type PaymentSummary, type SalesInvoiceSummary } from "./types";
import { HistoryList, Person, ReasonButton, ReviewNote, useMoney } from "./ui";

const BASE = "commerce/v1/payments";
const AMOUNT = /^\d{1,16}(\.\d{1,2})?$/;
const RATE = /^\d{1,12}(\.\d{1,6})?$/;

interface Side {
  party: string;
  partyFilter: string;
  documents: string;
  href: string;
  open: string[];
  toOpen: (row: never) => OpenDocument;
}

/** What each direction pays: whose documents, where they are listed and opened. */
const SIDES: Record<PaymentDirection, Side> = {
  out: {
    party: "catalog/v1/suppliers",
    partyFilter: "supplier_id",
    documents: "commerce/v1/supplier-bills",
    href: "/app/supplier-bills",
    open: ["approved", "partially_paid"],
    toOpen: (row: never) => {
      const b = row as BillSummary;
      return { id: b.id, number: b.number, reference: b.supplier_invoice_no, due_date: b.due_date, currency: b.currency, total: b.total, outstanding: b.outstanding };
    },
  },
  in: {
    party: "catalog/v1/customers",
    partyFilter: "customer_id",
    documents: "commerce/v1/sales-invoices",
    href: "/app/sales-invoices",
    open: ["issued", "partially_paid"],
    toOpen: (row: never) => {
      const i = row as SalesInvoiceSummary;
      return { id: i.id, number: i.number ?? "", reference: i.facility_code, due_date: i.due_date, currency: i.currency, total: i.total, outstanding: i.outstanding };
    },
  },
};

function useOpenDocuments(direction: PaymentDirection, partyId: string | null): OpenDocument[] | null {
  const side = SIDES[direction];
  const query = useMemo(() => ({ [side.partyFilter]: partyId ?? "", status: side.open, sort: "due", limit: "200" }), [partyId, side]);
  const { data } = useLoad<{ items: never[] }>(partyId ? side.documents : null, query);
  if (!partyId) return [];
  return data ? data.items.map(side.toOpen) : null;
}

export function PaymentsList({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("commerce.payment");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  const money = useMoney();
  return (
    <>
      <Ageing direction="in" />
      <Ageing direction="out" />
      {canWrite ? (
        <div className="toolbar">
          <div className="toolbar-spacer" />
          <Link href="/app/payments/new?direction=in" className="button button-secondary">
            {t("newIn")}
          </Link>
        </div>
      ) : null}
      <DocList<PaymentSummary>
        resource={BASE}
        label={t("list")}
        statuses={["posted", "cancelled"]}
        searchLabel={t("search")}
        empty={{ title: t("emptyTitle"), body: t("emptyBody") }}
        create={canWrite ? { href: "/app/payments/new?direction=out", label: t("newOut") } : undefined}
        href={(r) => `/app/payments/${r.id}`}
        number={(r) => r.number}
        columns={[
          { key: "number", label: tc("number"), render: (r) => r.number },
          { key: "status", label: tc("status"), render: (r) => <StatusCell status={r.status} /> },
          { key: "direction", label: t("direction"), render: (r) => t(`directions.${r.direction}`), sort: false, filter: false },
          {
            key: "party",
            label: t("party"),
            render: (r) => (
              <>
                <span className="code">{r.party_code}</span>
                <span className="cell-meta">{r.party_name}</span>
              </>
            ),
          },
          { key: "payment_date", label: t("date"), render: (r) => dates.date(r.payment_date), filter: { kind: "date" } },
          { key: "method", label: t("method"), render: (r) => t(`methods.${r.method}`), filter: false },
          { key: "reference", label: t("reference"), render: (r) => <span className="code">{r.reference ?? "—"}</span> },
          { key: "amount", label: t("amount"), render: (r) => <span className="num">{money(r.amount, r.currency)}</span>, filter: { kind: "number" } },
          { key: "unallocated", label: t("unallocated"), render: (r) => <span className="num">{money(r.unallocated, r.currency)}</span>, filter: { kind: "number" } },
        ]}
      />
    </>
  );
}

/** What is still owed per party, by how long it is past due. */
export function Ageing({ direction }: { direction: PaymentDirection }) {
  const t = useTranslations("commerce.payment");
  const money = useMoney();
  const dates = useDates();
  const id = useId();
  const query = useMemo(() => ({ direction }), [direction]);
  const { data, error, reload } = useLoad<{ as_of: string; rows: AgeingRow[] }>(`${BASE}/ageing`, query);
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const buckets = ["not_due", "days_1_30", "days_31_60", "days_61_90", "over_90"] as const;
  return (
    <section aria-labelledby={id} className="ageing">
      <h2 id={id} className="section-title">
        {t(`ageing.${direction}`)} <span className="cell-meta">{t("asOf", { date: dates.date(data.as_of) })}</span>
      </h2>
      {data.rows.length === 0 ? (
        <p className="field-hint">{t("ageing.empty")}</p>
      ) : (
        <div className="table-scroll">
          <table className="data-table data-table-compact">
            <thead>
              <tr>
                <th scope="col">{t("party")}</th>
                {buckets.map((b) => (
                  <th key={b} scope="col" className="num">
                    {t(`ageing.${b}`)}
                  </th>
                ))}
                <th scope="col" className="num">
                  {t("ageing.total")}
                </th>
                <th scope="col" className="num">
                  {t("ageing.on_account")}
                </th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <tr key={`${r.party_id}-${r.currency}`}>
                  <th scope="row">
                    <span className="code">{r.party_code}</span>
                    <span className="cell-meta">{r.party_name}</span>
                  </th>
                  {buckets.map((b) => (
                    <td key={b} className={`num${b !== "not_due" && Number(r[b]) > 0 ? " text-danger" : ""}`}>
                      {Number(r[b]) === 0 ? "—" : money(r[b], r.currency)}
                    </td>
                  ))}
                  <td className="num">
                    <strong>{money(r.total, r.currency)}</strong>
                  </td>
                  <td className="num">{Number(r.on_account) === 0 ? "—" : money(r.on_account, r.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

interface Draft {
  party: Option | null;
  payment_date: string;
  method: string;
  reference: string;
  currency: string;
  exchange_rate: string;
  amount: string;
  notes: string;
  allocations: Record<string, string>;
}

/** Fill allocations oldest due first, up to ``amount``. */
function autoAllocate(documents: OpenDocument[], amount: number): Record<string, string> {
  let left = Math.round(amount * 100);
  const result: Record<string, string> = {};
  for (const d of documents) {
    if (left <= 0) break;
    const owed = Math.round(Number(d.outstanding) * 100);
    const take = Math.min(owed, left);
    if (take > 0) result[d.id] = (take / 100).toFixed(2);
    left -= take;
  }
  return result;
}

export function PaymentView({ id, direction, partyId, documentId, canWrite }: { id: string; direction: PaymentDirection; partyId: string | null; documentId: string | null; canWrite: boolean }) {
  const isNew = id === "new";
  const { data, setData, error, reload } = useDocument<Payment>(isNew ? null : `${BASE}/${id}`);
  if (isNew) return canWrite ? <PaymentForm direction={direction} partyId={partyId} documentId={documentId} /> : null;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  return <PaymentDetail payment={data} onChange={setData} canWrite={canWrite} />;
}

function AllocationTable({
  documents,
  allocations,
  onChange,
  currency,
  direction,
}: {
  documents: OpenDocument[];
  allocations: Record<string, string>;
  onChange: (id: string, value: string) => void;
  currency: string;
  direction: PaymentDirection;
}) {
  const docHref = SIDES[direction].href;
  const t = useTranslations("commerce.payment");
  const tc = useTranslations("ops.cols");
  const money = useMoney();
  const dates = useDates();
  if (documents.length === 0) return <p className="field-hint">{t("noOpenDocuments")}</p>;
  return (
    <div className="table-scroll">
      <table className="data-table data-table-compact">
        <caption className="section-title">{direction === "in" ? t("openInvoices") : t("openDocuments")}</caption>
        <thead>
          <tr>
            <th scope="col">{tc("number")}</th>
            <th scope="col">{direction === "in" ? t("invoiceFacility") : t("documentRef")}</th>
            <th scope="col">{t("due")}</th>
            <th scope="col" className="num">{t("documentTotal")}</th>
            <th scope="col" className="num">{t("outstanding")}</th>
            <th scope="col">{t("allocate")}</th>
          </tr>
        </thead>
        <tbody>
          {documents.map((d) => {
            const value = allocations[d.id] ?? "";
            const wrong = d.currency !== currency;
            return (
              <tr key={d.id}>
                <td>
                  <Link className="link code" href={`${docHref}/${d.id}`}>
                    {d.number}
                  </Link>
                </td>
                <td className="code">{d.reference}</td>
                <td>{dates.date(d.due_date)}</td>
                <td className="num">{money(d.total, d.currency)}</td>
                <td className="num">{money(d.outstanding, d.currency)}</td>
                <td>
                  <input
                    className="input input-qty"
                    inputMode="decimal"
                    disabled={wrong}
                    title={wrong ? t("otherCurrency", { currency: d.currency }) : undefined}
                    aria-label={t("allocateTo", { number: d.number })}
                    aria-invalid={(value !== "" && (!AMOUNT.test(value) || Number(value) > Number(d.outstanding))) || undefined}
                    value={value}
                    onChange={(e) => onChange(d.id, e.target.value)}
                  />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

const allocationBody = (allocations: Record<string, string>) =>
  Object.entries(allocations)
    .filter(([, v]) => v.trim() !== "" && Number(v) > 0)
    .map(([document_id, amount]) => ({ document_id, amount: amount.trim() }));

function PaymentForm({ direction, partyId, documentId }: { direction: PaymentDirection; partyId: string | null; documentId: string | null }) {
  const t = useTranslations("commerce.payment");
  const td = useTranslations("ops.doc");
  const router = useRouter();
  const money = useMoney();
  const side = SIDES[direction];
  const ids = { date: useId(), method: useId(), reference: useId(), currency: useId(), rate: useId(), amount: useId(), notes: useId() };
  const [draft, setDraft] = useState<Draft>({
    party: partyId ? { id: partyId, label: "" } : null,
    payment_date: "",
    method: "bank_transfer",
    reference: "",
    currency: "",
    exchange_rate: "",
    amount: "",
    notes: "",
    allocations: {},
  });
  const update = (patch: Partial<Draft>) => setDraft((d) => ({ ...d, ...patch }));
  const documents = useOpenDocuments(direction, draft.party?.id ?? null);
  // the bill the payment was started from is paid in full by default
  const [seeded, setSeeded] = useState(false);
  if (!seeded && documentId && documents) {
    const document = documents.find((d) => d.id === documentId);
    if (document) setDraft((d) => ({ ...d, amount: document.outstanding, currency: document.currency, allocations: { [document.id]: document.outstanding } }));
    setSeeded(true);
  }
  const base = useCompany()?.base_currency ?? "INR";
  const currency = draft.currency || documents?.[0]?.currency || base;
  const allocated = Object.values(draft.allocations).reduce((sum, v) => sum + (AMOUNT.test(v.trim()) ? Number(v) : 0), 0);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const invalid =
    !draft.party ||
    !AMOUNT.test(draft.amount.trim()) ||
    Number(draft.amount) <= 0 ||
    allocated > Number(draft.amount) + 0.0001 ||
    Object.values(draft.allocations).some((v) => v.trim() !== "" && !AMOUNT.test(v.trim())) ||
    (draft.exchange_rate.trim() !== "" && !RATE.test(draft.exchange_rate.trim()));

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      const created = await api<Payment>(BASE, {
        method: "POST",
        body: {
          direction,
          party_id: draft.party?.id,
          payment_date: draft.payment_date || null,
          method: draft.method,
          reference: draft.reference.trim() || null,
          currency: draft.currency.trim().toUpperCase() || null,
          exchange_rate: draft.exchange_rate.trim() || null,
          amount: draft.amount.trim(),
          notes: draft.notes.trim() || null,
          allocations: allocationBody(draft.allocations),
        },
      });
      router.replace(`/app/payments/${created.id}`);
    } catch (failure) {
      setSaveError(failure);
    } finally {
      setSaving(false);
    }
  }

  return (
    <DocFrame back={{ href: "/app/payments", label: t("back") }} title={t(`new.${direction}`)}>
      <form className="doc-form" onSubmit={(e) => void save(e)}>
        <ErrorBanner error={saveError} />
        <div className="form-grid">
          <Picker label={t(`partyLabel.${direction}`)} value={draft.party} required resource={side.party} toOption={supplierOption} onChange={(party) => update({ party, allocations: {} })} />
          <div className="field">
            <label htmlFor={ids.date} className="field-label">
              {t("date")}
            </label>
            <input id={ids.date} type="date" className="input" value={draft.payment_date} onChange={(e) => update({ payment_date: e.target.value })} />
            <p className="field-hint">{t("dateHint")}</p>
          </div>
          <div className="field">
            <label htmlFor={ids.method} className="field-label">
              {t("method")}
            </label>
            <select id={ids.method} className="select" value={draft.method} onChange={(e) => update({ method: e.target.value })}>
              {PAYMENT_METHODS.map((m) => (
                <option key={m} value={m}>
                  {t(`methods.${m}`)}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.reference} className="field-label">
              {t("reference")}
            </label>
            <input id={ids.reference} className="input input-code" maxLength={200} value={draft.reference} onChange={(e) => update({ reference: e.target.value })} />
            <p className="field-hint">{t("referenceHint")}</p>
          </div>
          <div className="field">
            <label htmlFor={ids.amount} className="field-label">
              {t("amount")}
              <span aria-hidden="true"> *</span>
            </label>
            <input id={ids.amount} className="input input-qty" inputMode="decimal" required value={draft.amount} onChange={(e) => update({ amount: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor={ids.currency} className="field-label">
              {t("currency")}
            </label>
            <input id={ids.currency} className="input input-code" maxLength={3} placeholder={currency} value={draft.currency} onChange={(e) => update({ currency: e.target.value.toUpperCase() })} />
          </div>
          {draft.currency && draft.currency !== base ? (
            <div className="field">
              <label htmlFor={ids.rate} className="field-label">
                {t("exchangeRate")}
              </label>
              <input id={ids.rate} className="input" inputMode="decimal" value={draft.exchange_rate} onChange={(e) => update({ exchange_rate: e.target.value })} />
            </div>
          ) : null}
          <div className="field field-row">
            <label htmlFor={ids.notes} className="field-label">
              {t("notes")}
            </label>
            <textarea id={ids.notes} className="input" rows={2} maxLength={2000} value={draft.notes} onChange={(e) => update({ notes: e.target.value })} />
          </div>
        </div>
        {documents === null ? <Loading /> : null}
        {documents && draft.party ? (
          <>
            <div className="toolbar">
              <p className="field-hint">
                {t("allocatedOf", { allocated: money(allocated, currency), amount: money(Number(draft.amount) || 0, currency) })}
              </p>
              <div className="toolbar-spacer" />
              <button
                type="button"
                className="button button-secondary"
                disabled={!AMOUNT.test(draft.amount.trim()) || documents.length === 0}
                onClick={() => update({ allocations: autoAllocate(documents.filter((d) => d.currency === currency), Number(draft.amount)) })}
              >
                {t("autoAllocate")}
              </button>
            </div>
            <AllocationTable documents={documents} allocations={draft.allocations} currency={currency} direction={direction} onChange={(id, value) => update({ allocations: { ...draft.allocations, [id]: value } })} />
          </>
        ) : null}
        <div className="form-actions">
          <button type="submit" className="button button-primary" disabled={saving || invalid} aria-busy={saving || undefined}>
            {saving ? td("saving") : t("record")}
          </button>
        </div>
      </form>
    </DocFrame>
  );
}

function PaymentDetail({ payment, onChange, canWrite }: { payment: Payment; onChange: (p: Payment) => void; canWrite: boolean }) {
  const t = useTranslations("commerce.payment");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  const money = useMoney();
  const action = useAction<Payment>(onChange);
  const side = SIDES[payment.direction];
  const open = payment.status === "posted" && Number(payment.unallocated) > 0;
  const documents = useOpenDocuments(payment.direction, open ? payment.party_id : null);
  const [allocations, setAllocations] = useState<Record<string, string>>({});
  const wanted = allocationBody(allocations);
  const actions =
    payment.status === "posted" && canWrite ? (
      <>
        <ReasonButton
          label={t("cancel")}
          title={t("cancelTitle", { number: payment.number })}
          fieldLabel={t("reason")}
          danger
          busy={action.busy === "cancel"}
          onSubmit={(reason) => action.run("cancel", `${BASE}/${payment.id}/cancel`, { reason }, payment.version)}
        />
        {action.error ? (
          <div className="doc-actions-error">
            <ErrorBanner error={action.error} />
          </div>
        ) : null}
      </>
    ) : null;
  return (
    <DocFrame back={{ href: "/app/payments", label: t("back") }} title={payment.number} status={payment.status} actions={actions}>
      {payment.review_note ? <ReviewNote note={payment.review_note} /> : null}
      <Facts
        items={[
          [t("direction"), t(`directions.${payment.direction}`)],
          [t("party"), <span key="p"><span className="code">{payment.party_code}</span> · {payment.party_name}</span>],
          [t("date"), dates.date(payment.payment_date)],
          [t("method"), t(`methods.${payment.method}`)],
          [t("reference"), payment.reference ?? "—"],
          [t("amount"), money(payment.amount, payment.currency)],
          [t("allocated"), money(payment.allocated, payment.currency)],
          [t("unallocated"), money(payment.unallocated, payment.currency)],
          [t("notes"), payment.notes ?? "—"],
        ]}
      />
      {payment.allocations.length > 0 ? (
        <div className="table-scroll">
          <table className="data-table data-table-compact">
            <caption className="section-title">{t("allocations")}</caption>
            <thead>
              <tr>
                <th scope="col">{tc("number")}</th>
                <th scope="col" className="num">{t("amount")}</th>
                <th scope="col">{t("allocatedAt")}</th>
              </tr>
            </thead>
            <tbody>
              {payment.allocations.map((a, n) => (
                <tr key={n}>
                  <td>
                    <Link className="link code" href={`${side.href}/${a.document_id}`}>
                      {a.document_number}
                    </Link>
                  </td>
                  <td className="num">{money(a.amount, payment.currency)}</td>
                  <td>
                    {dates.dateTime(a.created_at)} <span className="cell-meta"><Person id={a.created_by} /></span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {open && canWrite && documents ? (
        <section className="doc-form">
          <AllocationTable
            documents={documents}
            allocations={allocations}
            currency={payment.currency}
            direction={payment.direction}
            onChange={(id, value) => setAllocations((a) => ({ ...a, [id]: value }))}
          />
          {documents.length > 0 ? (
            <div className="form-actions">
              <button
                type="button"
                className="button button-primary"
                disabled={wanted.length === 0 || action.busy !== null}
                aria-busy={action.busy === "allocate" || undefined}
                onClick={() =>
                  void action.run("allocate", `${BASE}/${payment.id}/allocate`, { allocations: wanted }, payment.version).then((done) => (done ? setAllocations({}) : undefined))
                }
              >
                {t("allocateRest")}
              </button>
            </div>
          ) : null}
        </section>
      ) : null}
      <HistoryList history={payment.history} />
    </DocFrame>
  );
}
