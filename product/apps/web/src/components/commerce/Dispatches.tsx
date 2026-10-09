"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import { api, type Paged } from "@/lib/api";
import { editableQty, isQuantity, useAction, useDates, useDocument, useLoad, usePlaces, useQty } from "../ops/data";
import { DocFrame } from "../ops/DocFrame";
import { DocList } from "../ops/DocList";
import { SkuLink, StockCodeLink, TraceLink } from "../ops/StockLinks";
import { ConfirmButton, ErrorBanner, Facts, Loading, StatusCell, TextField } from "../ops/ui";
import { EwayPanel } from "./EInvoice";
import { PartyBlock, PrintFrame, useCompany } from "./PrintDoc";
import { DISPATCH_STATUSES, type CustomerOrder, type CustomerOrderSummary, type Dispatch, type DispatchPlan, type DispatchSummary, type Transport } from "./types";
import { LineInput } from "./ui";

const BASE = "workflow/v1/dispatches";
const MODES: Transport["mode"][] = ["road", "rail", "air", "ship"];
/** Orders goods can leave against (commerce statuses). */
const DISPATCHABLE = ["in_progress", "ready", "partially_dispatched"];

export function DispatchesList({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("commerce.dn");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  return (
    <DocList<DispatchSummary>
      resource={BASE}
      label={t("list")}
      statuses={[...DISPATCH_STATUSES]}
      searchLabel={t("search")}
      empty={{ title: t("emptyTitle"), body: t("emptyBody") }}
      create={canWrite ? { href: "/app/dispatches/new", label: t("new") } : undefined}
      href={(r) => `/app/dispatches/${r.id}`}
      number={(r) => r.number}
      columns={[
        { key: "number", label: tc("number"), render: (r) => r.number },
        { key: "status", label: tc("status"), render: (r) => <StatusCell status={r.status} /> },
        { key: "order", label: t("order"), render: (r) => <span className="code">{r.customer_order_number}</span>, filter: { kind: "text" } },
        {
          key: "customer",
          label: t("customer"),
          render: (r) => (
            <>
              <span className="code">{r.customer_code}</span>
              <span className="cell-meta">{r.customer_name}</span>
            </>
          ),
          filter: { kind: "text" },
        },
        { key: "facility", label: t("facility"), render: (r) => <span className="code">{r.facility_code}</span>, filter: { kind: "text" } },
        { key: "dispatched", label: t("dispatchedAt"), render: (r) => dates.dateTime(r.dispatched_at), filter: { kind: "date" } },
        { key: "created", label: tc("created"), render: (r) => dates.dateTime(r.created_at), filter: { kind: "date" } },
      ]}
    />
  );
}

/** The dispatches of one customer order (on the order page), with a way to start the next one. */
export function OrderDispatches({ orderId, orderStatus, canCreate }: { orderId: string; orderStatus: string; canCreate: boolean }) {
  const t = useTranslations("commerce.dn");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  const { data } = useLoad<Paged<DispatchSummary>>(BASE, { customer_order_id: orderId, limit: 100 });
  const rows = data?.items ?? [];
  const open = DISPATCHABLE.includes(orderStatus);
  if (rows.length === 0 && !(open && canCreate)) return null;
  return (
    <section className="doc-section" aria-label={t("ofOrder")}>
      <div className="toolbar">
        <h3 className="section-title">{t("ofOrder")}</h3>
        <div className="toolbar-spacer" />
        {open && canCreate ? (
          <Link href={`/app/dispatches/new?order=${orderId}`} className="button button-primary button-small">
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
              <th scope="col">{t("dispatchedAt")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((d) => (
              <tr key={d.id}>
                <td data-label={tc("number")}>
                  <Link href={`/app/dispatches/${d.id}`} className="link code">
                    {d.number}
                  </Link>
                </td>
                <td data-label={tc("status")}>
                  <StatusCell status={d.status} />
                </td>
                <td data-label={t("dispatchedAt")}>{dates.dateTime(d.dispatched_at)}</td>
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

interface TransportDraft {
  mode: Transport["mode"];
  vehicle_number: string;
  transporter_name: string;
  transporter_id: string;
  document_number: string;
  document_date: string;
  distance_km: string;
}

const toTransportDraft = (x: Transport | null): TransportDraft => ({
  mode: x?.mode ?? "road",
  vehicle_number: x?.vehicle_number ?? "",
  transporter_name: x?.transporter_name ?? "",
  transporter_id: x?.transporter_id ?? "",
  document_number: x?.document_number ?? "",
  document_date: x?.document_date ?? "",
  distance_km: x?.distance_km?.toString() ?? "",
});

const toTransport = (d: TransportDraft) => ({
  mode: d.mode,
  vehicle_number: d.vehicle_number.trim().toUpperCase() || null,
  transporter_name: d.transporter_name.trim() || null,
  transporter_id: d.transporter_id.trim().toUpperCase() || null,
  document_number: d.document_number.trim() || null,
  document_date: d.document_date || null,
  distance_km: d.distance_km.trim() ? Number(d.distance_km) : null,
});

function TransportFields({ value, onChange }: { value: TransportDraft; onChange: (v: TransportDraft) => void }) {
  const t = useTranslations("commerce.dn");
  const modeId = useId();
  const set = (patch: Partial<TransportDraft>) => onChange({ ...value, ...patch });
  return (
    <div className="form-grid">
      <div className="field">
        <label htmlFor={modeId} className="field-label">
          {t("mode")}
        </label>
        <select id={modeId} className="select" value={value.mode} onChange={(e) => set({ mode: e.target.value as Transport["mode"] })}>
          {MODES.map((m) => (
            <option key={m} value={m}>
              {t(`modes.${m}`)}
            </option>
          ))}
        </select>
      </div>
      <TextField label={t("vehicle")} value={value.vehicle_number} max={20} code onChange={(vehicle_number) => set({ vehicle_number })} />
      <TextField label={t("transporter")} value={value.transporter_name} max={100} onChange={(transporter_name) => set({ transporter_name })} />
      <TextField label={t("transporterId")} hint={t("transporterIdHint")} value={value.transporter_id} max={20} code onChange={(transporter_id) => set({ transporter_id })} />
      <TextField label={t("lr")} value={value.document_number} max={100} onChange={(document_number) => set({ document_number })} />
      <TextField label={t("lrDate")} type="date" value={value.document_date} onChange={(document_date) => set({ document_date })} />
      <TextField label={t("distance")} type="number" max={4000} value={value.distance_km} onChange={(distance_km) => set({ distance_km })} />
    </div>
  );
}

interface ViewProps {
  id: string;
  orderId: string | null;
  canOperate: boolean;
  canInvoice: boolean;
}

export function DispatchView({ id, orderId, canOperate, canInvoice }: ViewProps) {
  const isNew = id === "new";
  const { data, setData, error, reload, waiting } = useDocument<Dispatch>(isNew ? null : `${BASE}/${id}`);
  if (isNew) return <DispatchCreator initialOrder={orderId} />;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  return <DispatchDetail dispatch={data} onChange={setData} waiting={waiting} canOperate={canOperate} canInvoice={canInvoice} />;
}

function DispatchCreator({ initialOrder }: { initialOrder: string | null }) {
  const t = useTranslations("commerce.dn");
  const td = useTranslations("ops.doc");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  const router = useRouter();
  const orderFieldId = useId();
  const { data: orders } = useLoad<Paged<CustomerOrderSummary>>("commerce/v1/customer-orders", { status: DISPATCHABLE, limit: 100 });
  const [order, setOrder] = useState(initialOrder ?? "");
  const { data: plan, error: planError } = useLoad<DispatchPlan>(order ? `workflow/v1/customer-orders/${order}/dispatchable` : null);
  const [quantities, setQuantities] = useState<Record<string, string>>({});
  const [transport, setTransport] = useState<TransportDraft>(toTransportDraft(null));
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);

  useEffect(() => {
    if (!plan) return;
    const ready = (l: DispatchPlan["lines"][number]) => Math.min(Number(l.remaining), Number(l.held));
    setQuantities(Object.fromEntries(plan.lines.map((l) => [l.order_line_id, ready(l) > 0 ? editableQty(String(ready(l))) : ""])));
  }, [plan]);

  const chosen = Object.entries(quantities).filter(([, q]) => q.trim() !== "" && Number(q) > 0);
  const invalid = Object.values(quantities).some((q) => q.trim() !== "" && !isQuantity(q));

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      const created = await api<Dispatch>(BASE, {
        method: "POST",
        body: {
          customer_order_id: order,
          lines: chosen.map(([order_line_id, quantity]) => ({ order_line_id, quantity: quantity.trim() })),
          transport: toTransport(transport),
          notes: notes.trim() || null,
        },
      });
      router.replace(`/app/dispatches/${created.id}`);
    } catch (failure) {
      setSaveError(failure);
      setSaving(false);
    }
  }

  return (
    <DocFrame back={{ href: "/app/dispatches", label: t("back") }} title={t("new")}>
      <form className="doc-form" onSubmit={(e) => void save(e)}>
        <ErrorBanner error={saveError} />
        <div className="form-grid">
          <div className="field">
            <label htmlFor={orderFieldId} className="field-label">
              {t("order")}
              <span aria-hidden="true"> *</span>
            </label>
            <select id={orderFieldId} className="select" required value={order} onChange={(e) => setOrder(e.target.value)}>
              <option value="">{orders?.items.length === 0 ? t("noOrders") : "—"}</option>
              {(orders?.items ?? []).map((o) => (
                <option key={o.id} value={o.id}>
                  {o.number} · {o.customer_code} {o.customer_name}
                </option>
              ))}
              {order && orders && !orders.items.some((o) => o.id === order) && plan ? <option value={order}>{plan.number}</option> : null}
            </select>
            <p className="field-hint">{t("orderHint")}</p>
          </div>
        </div>
        <ErrorBanner error={planError} />
        {plan ? (
          <table className="data-table">
            <caption className="section-title">{tc("lines")}</caption>
            <thead>
              <tr>
                <th scope="col">#</th>
                <th scope="col">{tc("sku")}</th>
                <th scope="col">{t("ordered")}</th>
                <th scope="col">{t("alreadyDispatched")}</th>
                <th scope="col">{t("onOpen")}</th>
                <th scope="col">{t("held")}</th>
                <th scope="col">{t("toDispatch")}</th>
              </tr>
            </thead>
            <tbody>
              {plan.lines.map((l) => {
                const value = quantities[l.order_line_id] ?? "";
                return (
                  <tr key={l.order_line_id}>
                    <td data-label="#">{l.line_no}</td>
                    <td data-label={tc("sku")}>
                      <SkuLink id={l.sku_id} code={l.sku_code} />
                      <span className="cell-meta">{l.sku_name}</span>
                    </td>
                    <td data-label={t("ordered")}>
                      {qty(l.ordered)} {l.uom_code}
                    </td>
                    <td data-label={t("alreadyDispatched")}>{qty(l.dispatched)}</td>
                    <td data-label={t("onOpen")}>{qty(l.on_open_dispatches)}</td>
                    <td data-label={t("held")}>{qty(l.held)}</td>
                    <td data-label={t("toDispatch")}>
                      <LineInput
                        label={t("toDispatchOf", { line: l.line_no })}
                        value={value}
                        placeholder={qty(l.remaining)}
                        invalid={value.trim() !== "" && (!isQuantity(value) || Number(value) > Number(l.remaining))}
                        onChange={(v) => setQuantities((q) => ({ ...q, [l.order_line_id]: v }))}
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : null}
        {plan ? (
          <>
            <h3 className="section-title">{t("transport")}</h3>
            <TransportFields value={transport} onChange={setTransport} />
            <TextField label={t("notes")} value={notes} max={2000} onChange={setNotes} wide />
          </>
        ) : null}
        <div className="form-actions">
          <button type="submit" className="button button-primary" disabled={saving || !plan || chosen.length === 0 || invalid} aria-busy={saving || undefined}>
            {saving ? td("saving") : td("saveDraft")}
          </button>
        </div>
      </form>
    </DocFrame>
  );
}

function DispatchDetail({ dispatch, onChange, waiting, canOperate, canInvoice }: { dispatch: Dispatch; onChange: (d: Dispatch) => void; waiting: boolean; canOperate: boolean; canInvoice: boolean }) {
  const t = useTranslations("commerce.dn");
  const td = useTranslations("ops.doc");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  const dates = useDates();
  const places = usePlaces();
  const action = useAction<Dispatch>(onChange);
  const path = `${BASE}/${dispatch.id}`;
  const go = (name: string) => action.run(name, `${path}/${name}`, undefined, dispatch.version);
  const s = dispatch.status;
  const active = dispatch.allocations.filter((a) => a.status === "active");
  const unpicked = active.some((a) => Number(a.picked_quantity) < Number(a.quantity));
  const editsTransport = canOperate && (s === "draft" || s === "ready");

  const actions = (
    <>
      {s === "draft" && canOperate ? <ConfirmButton label={t("reserve")} title={t("reserveTitle", { number: dispatch.number })} body={t("reserveBody")} busy={action.busy === "reserve"} onConfirm={() => go("reserve")} /> : null}
      {s === "ready" && canOperate ? (
        <>
          <Link href={`/app/scan?task=dispatch_pick&id=${dispatch.id}`} className="button button-secondary">
            {t("pickByScan")}
          </Link>
          <ConfirmButton
            label={t("dispatch")}
            title={t("dispatchTitle", { number: dispatch.number })}
            body={unpicked ? t("dispatchUnpicked") : t("dispatchBody")}
            busy={action.busy === "dispatch"}
            onConfirm={() => go("dispatch")}
          />
        </>
      ) : null}
      {(s === "draft" || s === "ready") && canOperate ? (
        <ConfirmButton label={td("cancel")} title={td("cancelTitle", { number: dispatch.number })} body={t("cancelBody")} danger busy={action.busy === "cancel"} onConfirm={() => go("cancel")} />
      ) : null}
      {s === "dispatched" ? (
        <Link href={`/app/dispatches/${dispatch.id}/print`} className="button button-secondary">
          {t("deliveryNote")}
        </Link>
      ) : null}
      {s === "dispatched" && canInvoice ? (
        <Link href={`/app/sales-invoices/new?customer=${dispatch.customer_id}&dispatch=${dispatch.id}`} className="button button-primary">
          {t("invoice")}
        </Link>
      ) : null}
    </>
  );

  return (
    <DocFrame
      back={{ href: "/app/dispatches", label: t("back") }}
      title={dispatch.number}
      status={dispatch.status}
      waiting={waiting}
      lastError={dispatch.last_error}
      actionError={action.error}
      actions={actions}
    >
      <Facts
        items={[
          [
            t("order"),
            <Link key="o" href={`/app/customer-orders/${dispatch.customer_order_id}`} className="link code">
              {dispatch.customer_order_number}
            </Link>,
          ],
          [t("customer"), `${dispatch.customer_code} · ${dispatch.customer_name}`],
          [t("facility"), <span key="f" className="code">{dispatch.facility_code}</span>],
          [t("dispatchedAt"), dates.dateTime(dispatch.dispatched_at)],
          ...(dispatch.notes ? ([[t("notes"), dispatch.notes]] as [string, React.ReactNode][]) : []),
        ]}
      />
      {editsTransport ? <TransportEditor dispatch={dispatch} onSaved={onChange} /> : <TransportFacts transport={dispatch.transport} />}
      {s === "dispatched" && canInvoice ? <EwayPanel dispatchId={dispatch.id} canWrite={canInvoice} /> : null}
      <table className="data-table">
        <caption className="section-title">{tc("lines")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("orderLine")}</th>
            <th scope="col">{tc("sku")}</th>
            <th scope="col">{tc("quantity")}</th>
            <th scope="col">{t("sent")}</th>
          </tr>
        </thead>
        <tbody>
          {dispatch.lines.map((l) => (
            <tr key={l.id}>
              <td data-label={t("orderLine")}>{l.order_line_no}</td>
              <td data-label={tc("sku")}>
                <SkuLink id={l.sku_id} code={l.sku_code} />
                <span className="cell-meta">{l.sku_name}</span>
              </td>
              <td data-label={tc("quantity")}>
                {qty(l.quantity)} {l.uom_code}
              </td>
              <td data-label={t("sent")}>{qty(l.dispatched_quantity)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {active.length > 0 ? (
        <table className="data-table">
          <caption className="section-title">{t("allotted")}</caption>
          <thead>
            <tr>
              <th scope="col">{tc("code")}</th>
              <th scope="col">{t("store")}</th>
              <th scope="col">{tc("quantity")}</th>
              <th scope="col">{t("picked")}</th>
              <th scope="col">{t("expiry")}</th>
            </tr>
          </thead>
          <tbody>
            {active.map((a) => (
              <tr key={a.reservation_id}>
                <td data-label={tc("code")}>
                  <StockCodeLink code={a.code} />
                </td>
                <td data-label={t("store")}>
                  <span className="code">{places.storeCode(a.store_id)}</span>
                </td>
                <td data-label={tc("quantity")}>{qty(a.quantity)}</td>
                <td data-label={t("picked")}>
                  {Number(a.picked_quantity) >= Number(a.quantity) ? <span className="badge badge-ok">{qty(a.picked_quantity)}</span> : qty(a.picked_quantity)}
                </td>
                <td data-label={t("expiry")}>{dates.date(a.expiry_date)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      {dispatch.items.length > 0 ? (
        <table className="data-table">
          <caption className="section-title">{t("items")}</caption>
          <thead>
            <tr>
              <th scope="col">{tc("code")}</th>
              <th scope="col">{tc("sku")}</th>
              <th scope="col">{tc("quantity")}</th>
              <th scope="col">{t("expiry")}</th>
            </tr>
          </thead>
          <tbody>
            {dispatch.items.map((i) => (
              <tr key={i.stock_item_id}>
                <td data-label={tc("code")}>
                  <TraceLink id={i.stock_item_id} code={i.code} />
                </td>
                <td data-label={tc("sku")}>
                  <SkuLink id={i.sku_id} code={i.sku_code} />
                </td>
                <td data-label={tc("quantity")}>{qty(i.quantity)}</td>
                <td data-label={t("expiry")}>{dates.date(i.expiry_date)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </DocFrame>
  );
}

function TransportFacts({ transport }: { transport: Transport | null }) {
  const t = useTranslations("commerce.dn");
  const dates = useDates();
  if (!transport) return null;
  return (
    <section aria-label={t("transport")}>
      <h3 className="section-title">{t("transport")}</h3>
      <Facts
        items={[
          [t("mode"), t(`modes.${transport.mode}`)],
          [t("vehicle"), transport.vehicle_number ?? "—"],
          [t("transporter"), [transport.transporter_name, transport.transporter_id].filter(Boolean).join(" · ") || "—"],
          [t("lr"), transport.document_number ? `${transport.document_number} · ${dates.date(transport.document_date)}` : "—"],
          [t("distance"), transport.distance_km?.toString() ?? "—"],
        ]}
      />
    </section>
  );
}

function TransportEditor({ dispatch, onSaved }: { dispatch: Dispatch; onSaved: (d: Dispatch) => void }) {
  const t = useTranslations("commerce.dn");
  const td = useTranslations("ops.doc");
  const initial = toTransportDraft(dispatch.transport);
  const [draft, setDraft] = useState<TransportDraft | null>(null);
  const current = draft ?? initial;
  const dirty = JSON.stringify(toTransport(current)) !== JSON.stringify(toTransport(initial));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      onSaved(await api<Dispatch>(`${BASE}/${dispatch.id}/transport`, { method: "PUT", body: toTransport(current), version: dispatch.version }));
      setDraft(null);
    } catch (failure) {
      setError(failure);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="doc-form" aria-label={t("transport")} onSubmit={(e) => void save(e)}>
      <h3 className="section-title">{t("transport")}</h3>
      <ErrorBanner error={error} />
      <TransportFields value={current} onChange={setDraft} />
      <div className="form-actions">
        <button type="submit" className="button button-secondary" disabled={saving || !dirty} aria-busy={saving || undefined}>
          {saving ? td("saving") : t("saveTransport")}
        </button>
      </div>
    </form>
  );
}

export function DeliveryNotePrint({ id }: { id: string }) {
  const t = useTranslations("commerce.dn");
  const tp = useTranslations("commerce.print");
  const { data: dispatch, error, reload } = useLoad<Dispatch>(`${BASE}/${id}`);
  const { data: order } = useLoad<CustomerOrder>(dispatch ? `commerce/v1/customer-orders/${dispatch.customer_order_id}` : null);
  const company = useCompany();
  const dates = useDates();
  const qty = useQty();
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!dispatch) return <Loading />;
  const sender = company?.legal_name ?? company?.company_name ?? order?.facility.name ?? dispatch.facility_code;
  const x = dispatch.transport;
  const bySku = new Map<string, Dispatch["items"]>();
  for (const item of dispatch.items) bySku.set(item.sku_id, [...(bySku.get(item.sku_id) ?? []), item]);
  return (
    <PrintFrame back={{ href: `/app/dispatches/${dispatch.id}`, label: dispatch.number }} title={dispatch.number}>
      <header className="print-head">
        <div>
          <p className="print-company">{sender}</p>
          <h2 className="print-title">{tp("deliveryNote")}</h2>
        </div>
        <dl className="print-meta">
          <div>
            <dt>{tp("number")}</dt>
            <dd className="code">{dispatch.number}</dd>
          </div>
          <div>
            <dt>{t("dispatchedAt")}</dt>
            <dd>{dates.date(dispatch.dispatched_at)}</dd>
          </div>
          <div>
            <dt>{t("order")}</dt>
            <dd className="code">{dispatch.customer_order_number}</dd>
          </div>
          {order?.customer_ref ? (
            <div>
              <dt>{t("customerRef")}</dt>
              <dd>{order.customer_ref}</dd>
            </div>
          ) : null}
          {x?.vehicle_number ? (
            <div>
              <dt>{t("vehicle")}</dt>
              <dd className="code">{x.vehicle_number}</dd>
            </div>
          ) : null}
          {x?.document_number ? (
            <div>
              <dt>{t("lr")}</dt>
              <dd>
                {x.document_number} {x.document_date ? `· ${dates.date(x.document_date)}` : ""}
              </dd>
            </div>
          ) : null}
        </dl>
      </header>
      <div className="print-parties">
        {order ? (
          <>
            <PartyBlock heading={tp("from")} party={{ name: sender === order.facility.name ? sender : `${sender} — ${order.facility.name}`, tax_id: order.facility.tax_id }} address={order.facility.address} taxLabel={tp("taxId")} />
            <PartyBlock heading={tp("shipTo")} party={order.customer} address={order.customer.shipping_address ?? order.customer.address} taxLabel={tp("taxId")} />
          </>
        ) : (
          <PartyBlock heading={tp("shipTo")} party={{ name: dispatch.customer_name, code: dispatch.customer_code, tax_id: null }} taxLabel={tp("taxId")} />
        )}
      </div>
      <table className="print-table">
        <thead>
          <tr>
            <th>#</th>
            <th>{tp("item")}</th>
            <th>{t("batches")}</th>
            <th className="num">{tp("quantity")}</th>
          </tr>
        </thead>
        <tbody>
          {dispatch.lines.map((l) => (
            <tr key={l.id}>
              <td>{l.order_line_no}</td>
              <td>
                <span className="code">{l.sku_code}</span> {l.sku_name}
              </td>
              <td>
                {(bySku.get(l.sku_id) ?? []).map((i) => (
                  <div key={i.stock_item_id} className="print-note">
                    <span className="code">{i.code}</span> × {qty(i.quantity)}
                    {i.expiry_date ? ` · ${t("expires", { date: dates.date(i.expiry_date) })}` : ""}
                  </div>
                ))}
              </td>
              <td className="num">
                {qty(l.dispatched_quantity)} {l.uom_code}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {dispatch.notes ? <p className="print-note">{dispatch.notes}</p> : null}
      <footer className="print-sign">
        <p>{tp("authorised", { name: sender })}</p>
        <p className="print-sign-line">{tp("signatory")}</p>
      </footer>
      <footer className="print-sign">
        <p className="print-sign-line">{t("receivedBy")}</p>
      </footer>
    </PrintFrame>
  );
}
