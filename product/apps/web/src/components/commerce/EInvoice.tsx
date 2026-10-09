"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import { api, ApiError, type Paged } from "@/lib/api";
import { Icon } from "../Icon";
import { useAction, useDates, useLoad } from "../ops/data";
import { ConfirmButton, ErrorBanner, Facts, Loading } from "../ops/ui";
import type { DispatchEway, EInvoiceDelivery, EInvoiceSetting, PortalProblem, SalesInvoice } from "./types";
import { Person, ReasonButton, useMoney } from "./ui";

const BASE = "commerce/v1";
const FINAL = new Set(["issued", "partially_paid", "paid"]);

/** `datetime-local` input value as an instant in the browser's zone. */
const toInstant = (local: string) => new Date(local).toISOString();

function download(name: string, data: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

/** What the portal (or our own checks) said, with the list of things to fix. */
export function PortalProblemBanner({ problem }: { problem: PortalProblem | null }) {
  if (!problem) return null;
  return (
    <div className="banner banner-danger" role="alert">
      <Icon name="warning" size={20} />
      <div>
        <p>
          <span className="code">{problem.code}</span> {problem.detail}
        </p>
        {problem.problems?.length ? (
          <ul className="problem-list">
            {problem.problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        ) : null}
      </div>
    </div>
  );
}

/** The checks an invoice failed before it could go to the portal (missing HSN codes, PIN codes…). */
function ProblemList({ error }: { error: unknown }) {
  const problems = error instanceof ApiError ? error.extras.problems : undefined;
  if (!Array.isArray(problems) || problems.length === 0) return null;
  return (
    <ul className="problem-list issue-list">
      {problems.map((p) => (
        <li key={String(p)}>{String(p)}</li>
      ))}
    </ul>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string, describedBy?: string) => React.ReactNode }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id} className="field-label">
        {label}
      </label>
      {children(id, hint ? `${id}-hint` : undefined)}
      {hint ? (
        <p id={`${id}-hint`} className="field-hint">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

// --- invoice ----------------------------------------------------------------------------------------

/** The invoice's e-invoice: status, the IRP JSON for a manual upload, a manual IRN, retry and IRN cancel. */
export function EInvoicePanel({ invoice, onChange, canWrite }: { invoice: SalesInvoice; onChange: (i: SalesInvoice) => void; canWrite: boolean }) {
  const t = useTranslations("commerce.einv");
  const ti = useTranslations("commerce.inv");
  const dates = useDates();
  const action = useAction<SalesInvoice>(onChange);
  const [entering, setEntering] = useState(false);
  const [fetching, setFetching] = useState(false);
  const [fetchError, setFetchError] = useState<unknown>(null);
  const titleId = useId();
  const e = invoice.einvoice_status;
  if (e === "not_applicable" || (!FINAL.has(invoice.status) && e !== "cancelled")) return null;
  const path = `${BASE}/sales-invoices/${invoice.id}`;
  const waiting = e === "not_configured" || e === "failed";

  const getJson = async () => {
    setFetching(true);
    setFetchError(null);
    try {
      download(`${(invoice.number ?? "invoice").replaceAll("/", "-")}.json`, await api<unknown>(`${path}/irp-json`));
    } catch (failure) {
      setFetchError(failure);
    } finally {
      setFetching(false);
    }
  };

  return (
    <section className="doc-section" aria-labelledby={titleId}>
      <h3 id={titleId} className="section-title">
        {t("title")}
      </h3>
      <p className="field-hint">{t(`hint.${e}`)}</p>
      {e === "failed" ? <PortalProblemBanner problem={invoice.einvoice_error} /> : null}
      {invoice.irn ? (
        <Facts
          items={[
            [ti("einvoice"), ti(`einvoiceStatus.${e}`)],
            [ti("irn"), <span key="irn" className="code text-break">{invoice.irn}</span>],
            [t("ackNo"), <span key="ack" className="code">{invoice.ack_no ?? "—"}</span>],
            [t("ackDate"), dates.dateTime(invoice.ack_date)],
          ]}
        />
      ) : null}
      {canWrite ? (
        <div className="form-actions form-actions-start">
          {waiting || e === "registered" ? (
            <button type="button" className="button button-secondary" onClick={() => void getJson()} disabled={fetching} aria-busy={fetching || undefined}>
              {t("downloadJson")}
            </button>
          ) : null}
          {waiting && !entering ? (
            <button type="button" className="button button-secondary" onClick={() => setEntering(true)}>
              {t("enterIrn")}
            </button>
          ) : null}
          {e === "failed" ? (
            <ConfirmButton label={t("retry")} title={t("retryTitle")} body={t("retryBody")} busy={action.busy === "retry"} onConfirm={() => action.run("retry", `${path}/einvoice/retry`, undefined, invoice.version)} />
          ) : null}
          {e === "registered" ? (
            <ReasonButton
              label={t("irnCancelled")}
              title={t("irnCancelledTitle")}
              fieldLabel={t("irnCancelledReason")}
              danger
              busy={action.busy === "irnCancelled"}
              onSubmit={(reason) => action.run("irnCancelled", `${path}/irn-cancelled`, { reason }, invoice.version)}
            />
          ) : null}
        </div>
      ) : null}
      <ErrorBanner error={fetchError} />
      <ProblemList error={fetchError} />
      <ErrorBanner error={action.error} />
      {entering && waiting ? (
        <IrnForm
          busy={action.busy === "irn"}
          onCancel={() => setEntering(false)}
          onSubmit={async (body) => {
            if (await action.run("irn", `${path}/irn`, body, invoice.version)) setEntering(false);
          }}
        />
      ) : null}
    </section>
  );
}

function IrnForm({ busy, onCancel, onSubmit }: { busy: boolean; onCancel: () => void; onSubmit: (body: Record<string, string | null>) => Promise<void> }) {
  const t = useTranslations("commerce.einv");
  const common = useTranslations("catalog.common");
  const [irn, setIrn] = useState("");
  const [ackNo, setAckNo] = useState("");
  const [ackDate, setAckDate] = useState("");
  const [qr, setQr] = useState("");
  return (
    <form
      className="form-grid form-grid-3"
      aria-label={t("enterIrn")}
      onSubmit={(event) => {
        event.preventDefault();
        void onSubmit({ irn: irn.trim(), ack_no: ackNo.trim(), ack_date: toInstant(ackDate), signed_qr: qr.trim() || null });
      }}
    >
      <Field label={t("irn")} hint={t("irnHint")}>
        {(id, hint) => <input id={id} className="input input-code" required pattern="[0-9a-fA-F]{64}" maxLength={64} value={irn} aria-describedby={hint} onChange={(e) => setIrn(e.target.value)} />}
      </Field>
      <Field label={t("ackNo")}>
        {(id) => <input id={id} className="input input-code" required inputMode="numeric" pattern="[0-9]{1,20}" maxLength={20} value={ackNo} onChange={(e) => setAckNo(e.target.value)} />}
      </Field>
      <Field label={t("ackDate")}>
        {(id) => <input id={id} className="input" type="datetime-local" required value={ackDate} onChange={(e) => setAckDate(e.target.value)} />}
      </Field>
      <div className="field form-grid-span">
        <Field label={t("signedQr")} hint={t("signedQrHint")}>
          {(id, hint) => <textarea id={id} className="input input-code" rows={3} maxLength={4000} value={qr} aria-describedby={hint} onChange={(e) => setQr(e.target.value)} />}
        </Field>
      </div>
      <div className="form-actions">
        <button type="button" className="button button-secondary" onClick={onCancel}>
          {common("cancel")}
        </button>
        <button type="submit" className="button button-primary" disabled={busy} aria-busy={busy || undefined}>
          {t("saveIrn")}
        </button>
      </div>
    </form>
  );
}

// --- dispatch ---------------------------------------------------------------------------------------

/** A posted dispatch's value against the e-way bill threshold, its e-way bill, manual entry and retry. */
export function EwayPanel({ dispatchId, canWrite }: { dispatchId: string; canWrite: boolean }) {
  const t = useTranslations("commerce.einv");
  const common = useTranslations("catalog.common");
  const dates = useDates();
  const money = useMoney();
  const titleId = useId();
  const { data, setData, error, reload } = useLoad<DispatchEway>(`${BASE}/dispatches/${dispatchId}/eway`);
  const action = useAction<DispatchEway>(setData);
  const [entering, setEntering] = useState(false);
  const [number, setNumber] = useState("");
  const [date, setDate] = useState("");
  const [until, setUntil] = useState("");
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const s = data.eway_status;
  const path = `${BASE}/dispatches/${dispatchId}/eway-bill`;

  return (
    <section className="doc-section" aria-labelledby={titleId}>
      <h3 id={titleId} className="section-title">
        {t("eway.title")}
      </h3>
      <p className="field-hint">{t(`eway.hint.${s}`, { threshold: money(data.threshold, "INR") })}</p>
      {s === "failed" ? <PortalProblemBanner problem={data.eway_error} /> : null}
      <Facts
        items={[
          [t("eway.value"), data.value === null ? "—" : money(data.value, "INR")],
          [t("eway.status"), t(`eway.statuses.${s}`)],
          ...(data.eway_bill_no
            ? ([
                [t("eway.number"), <span key="n" className="code">{data.eway_bill_no}</span>],
                [t("eway.date"), dates.dateTime(data.eway_bill_date)],
                [t("eway.validUntil"), data.eway_valid_until ? dates.dateTime(data.eway_valid_until) : "—"],
              ] as [string, React.ReactNode][])
            : []),
        ]}
      />
      {canWrite && s !== "pending" && s !== "generated" ? (
        <div className="form-actions form-actions-start">
          {!entering ? (
            <button type="button" className="button button-secondary" onClick={() => setEntering(true)}>
              {t("eway.enter")}
            </button>
          ) : null}
          {s === "failed" ? (
            <ConfirmButton label={t("retry")} title={t("eway.retryTitle")} body={t("eway.retryBody")} busy={action.busy === "retry"} onConfirm={() => action.run("retry", `${path}/retry`)} />
          ) : null}
        </div>
      ) : null}
      <ErrorBanner error={action.error} />
      {entering && s !== "pending" && s !== "generated" ? (
        <form
          className="form-grid form-grid-3"
          aria-label={t("eway.enter")}
          onSubmit={async (event) => {
            event.preventDefault();
            const body = { eway_bill_no: number.trim(), eway_bill_date: toInstant(date), valid_until: until ? toInstant(until) : null };
            if (await action.run("enter", path, body)) setEntering(false);
          }}
        >
          <Field label={t("eway.number")} hint={t("eway.numberHint")}>
            {(id, hint) => <input id={id} className="input input-code" required inputMode="numeric" pattern="[0-9]{12}" maxLength={12} value={number} aria-describedby={hint} onChange={(e) => setNumber(e.target.value)} />}
          </Field>
          <Field label={t("eway.date")}>
            {(id) => <input id={id} className="input" type="datetime-local" required value={date} onChange={(e) => setDate(e.target.value)} />}
          </Field>
          <Field label={t("eway.validUntil")}>
            {(id) => <input id={id} className="input" type="datetime-local" value={until} onChange={(e) => setUntil(e.target.value)} />}
          </Field>
          <div className="form-actions">
            <button type="button" className="button button-secondary" onClick={() => setEntering(false)}>
              {common("cancel")}
            </button>
            <button type="submit" className="button button-primary" disabled={action.busy === "enter"} aria-busy={action.busy === "enter" || undefined}>
              {t("eway.save")}
            </button>
          </div>
        </form>
      ) : null}
    </section>
  );
}

// --- administration > integrations ------------------------------------------------------------------------

/** Administration > Integrations: e-invoice and e-way bill settings per GSTIN, and the log of portal calls. */
export function IntegrationsView({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("commerce.einv");
  const { data, setData, error, reload } = useLoad<EInvoiceSetting[]>(`${BASE}/einvoice/settings`);
  const [logs, setLogs] = useState(0);
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const missing = data.some((s) => s.credentials === "missing");
  return (
    <div className="settings-stack">
      <section className="settings-section settings-narrow" aria-labelledby="einv-about">
        <h2 id="einv-about" className="section-title">
          {t("settings.title")}
        </h2>
        <p className="field-hint">{t("settings.hint")}</p>
        <div className={`banner ${missing ? "banner-warning" : "banner-info"}`} role="status">
          <Icon name={missing ? "warning" : "check"} size={20} />
          <span>{missing ? t("settings.credentialsMissing") : t("settings.credentialsPresent")}</span>
        </div>
        <p className="field-hint">{t("settings.credentialsWhere")}</p>
      </section>
      {data.length === 0 ? <p className="field-hint">{t("settings.noGstin")}</p> : null}
      {data.map((s) => (
        <SettingForm
          key={s.gstin}
          setting={s}
          canWrite={canWrite}
          onSaved={(saved) => setData(data.map((x) => (x.gstin === saved.gstin ? saved : x)))}
          onTested={() => setLogs((n) => n + 1)}
          onStale={reload}
        />
      ))}
      <DeliveryLog refresh={logs} />
    </div>
  );
}

interface Draft {
  provider: EInvoiceSetting["provider"];
  gsp_name: string;
  mode: EInvoiceSetting["mode"];
  api_base_url: string;
  enabled: boolean;
  eway_enabled: boolean;
  eway_threshold: string;
}

const draftOf = (s: EInvoiceSetting): Draft => ({
  provider: s.provider,
  gsp_name: s.gsp_name ?? "",
  mode: s.mode,
  api_base_url: s.api_base_url ?? "",
  enabled: s.enabled,
  eway_enabled: s.eway_enabled,
  eway_threshold: s.eway_threshold,
});

function SettingForm({
  setting: s,
  canWrite,
  onSaved,
  onTested,
  onStale,
}: {
  setting: EInvoiceSetting;
  canWrite: boolean;
  onSaved: (s: EInvoiceSetting) => void;
  onTested: () => void;
  onStale: () => void;
}) {
  const t = useTranslations("commerce.einv");
  const dates = useDates();
  const titleId = useId();
  const [draft, setDraft] = useState<Draft>(draftOf(s));
  useEffect(() => setDraft(draftOf(s)), [s]);
  const [busy, setBusy] = useState<"save" | "test" | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const [test, setTest] = useState<{ ok: boolean; error: PortalProblem | null; duration_ms: number } | null>(null);
  const set = (patch: Partial<Draft>) => {
    setSaved(false);
    setDraft({ ...draft, ...patch });
  };
  const dirty = JSON.stringify(draft) !== JSON.stringify(draftOf(s)) || !s.configured;

  const save = async () => {
    setBusy("save");
    setError(null);
    try {
      const body = {
        ...draft,
        gsp_name: draft.provider === "gsp" ? draft.gsp_name.trim() || null : null,
        api_base_url: draft.api_base_url.trim() || null,
        eway_enabled: draft.enabled && draft.eway_enabled,
      };
      onSaved(await api<EInvoiceSetting>(`${BASE}/einvoice/settings/${s.gstin}`, { method: "PUT", body, version: s.configured ? s.version : undefined }));
      setSaved(true);
    } catch (failure) {
      setError(failure);
      if (failure instanceof ApiError && failure.status === 412) onStale();
    } finally {
      setBusy(null);
    }
  };

  const runTest = async () => {
    setBusy("test");
    setError(null);
    setTest(null);
    try {
      setTest(await api(`${BASE}/einvoice/settings/${s.gstin}/test`, { method: "POST" }));
      onTested();
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(null);
    }
  };

  return (
    <form
      className="settings-section"
      aria-labelledby={titleId}
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <h2 id={titleId} className="section-title">
        <span className="code">{s.gstin}</span> · {s.facilities.map((f) => f.code).join(", ") || t("settings.noFacility")}
      </h2>
      <p className="field-hint">
        {s.configured ? (s.enabled ? t("settings.on") : t("settings.off")) : t("settings.notConfigured")}
        {s.updated_by ? (
          <>
            {" · "}
            {t.rich("settings.updated", { by: () => <Person id={s.updated_by} />, at: dates.dateTime(s.updated_at) })}
          </>
        ) : null}
      </p>
      <div className="form-grid form-grid-3">
        <Field label={t("settings.provider")}>
          {(id) => (
            <select id={id} className="select" disabled={!canWrite} value={draft.provider} onChange={(e) => set({ provider: e.target.value as Draft["provider"] })}>
              <option value="nic_irp">{t("settings.providers.nic_irp")}</option>
              <option value="gsp">{t("settings.providers.gsp")}</option>
            </select>
          )}
        </Field>
        {draft.provider === "gsp" ? (
          <Field label={t("settings.gspName")}>
            {(id) => <input id={id} className="input" readOnly={!canWrite} maxLength={100} value={draft.gsp_name} onChange={(e) => set({ gsp_name: e.target.value })} />}
          </Field>
        ) : null}
        <Field label={t("settings.mode")}>
          {(id) => (
            <select id={id} className="select" disabled={!canWrite} value={draft.mode} onChange={(e) => set({ mode: e.target.value as Draft["mode"] })}>
              <option value="sandbox">{t("settings.modes.sandbox")}</option>
              <option value="production">{t("settings.modes.production")}</option>
            </select>
          )}
        </Field>
        <Field label={t("settings.url")} hint={t("settings.urlHint", { url: s.base_url ?? "—" })}>
          {(id, hint) => (
            <input id={id} className="input" type="url" pattern="https://.+" readOnly={!canWrite} maxLength={300} placeholder="https://" value={draft.api_base_url} aria-describedby={hint} onChange={(e) => set({ api_base_url: e.target.value })} />
          )}
        </Field>
        <Field label={t("settings.threshold")} hint={t("settings.thresholdHint")}>
          {(id, hint) => (
            <input id={id} className="input" type="number" inputMode="decimal" min={0} step="0.01" required readOnly={!canWrite} value={draft.eway_threshold} aria-describedby={hint} onChange={(e) => set({ eway_threshold: e.target.value })} />
          )}
        </Field>
      </div>
      <div className="field-check">
        <input id={`${titleId}-on`} type="checkbox" className="checkbox" disabled={!canWrite} checked={draft.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
        <label htmlFor={`${titleId}-on`}>{t("settings.enabled")}</label>
      </div>
      <div className="field-check">
        <input id={`${titleId}-eway`} type="checkbox" className="checkbox" disabled={!canWrite || !draft.enabled} checked={draft.enabled && draft.eway_enabled} onChange={(e) => set({ eway_enabled: e.target.checked })} />
        <label htmlFor={`${titleId}-eway`}>{t("settings.ewayEnabled")}</label>
      </div>
      <div aria-live="polite">
        {saved ? (
          <p className="banner banner-info" role="status">
            {t("settings.saved")}
          </p>
        ) : null}
        {test ? (
          test.ok ? (
            <p className="banner banner-info" role="status">
              {t("settings.testOk", { ms: test.duration_ms })}
            </p>
          ) : (
            <PortalProblemBanner problem={test.error} />
          )
        ) : null}
        <ErrorBanner error={error} />
      </div>
      {canWrite ? (
        <div className="form-actions">
          {s.configured && s.credentials === "present" ? (
            <button type="button" className="button button-secondary" disabled={busy !== null} aria-busy={busy === "test" || undefined} onClick={() => void runTest()}>
              {t("settings.test")}
            </button>
          ) : null}
          <button type="submit" className="button button-primary" disabled={busy !== null || !dirty} aria-busy={busy === "save" || undefined}>
            {t("settings.save")}
          </button>
        </div>
      ) : null}
    </form>
  );
}

const KINDS = ["irn", "eway", "test"] as const;

function DeliveryLog({ refresh }: { refresh: number }) {
  const t = useTranslations("commerce.einv");
  const dates = useDates();
  const titleId = useId();
  const [kind, setKind] = useState("");
  const { data, error, reload } = useLoad<Paged<EInvoiceDelivery>>(`${BASE}/einvoice/deliveries`, { kind: kind || undefined, limit: 50 });
  useEffect(() => {
    if (refresh > 0) reload();
  }, [refresh, reload]);
  return (
    <section className="settings-section" aria-labelledby={titleId}>
      <h2 id={titleId} className="section-title">
        {t("log.title")}
      </h2>
      <p className="field-hint">{t("log.hint")}</p>
      <div className="toolbar">
        <Field label={t("log.kind")}>
          {(id) => (
            <select id={id} className="select" value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="">{t("log.all")}</option>
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(`log.kinds.${k}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <div className="toolbar-spacer" />
        <button type="button" className="button button-secondary" onClick={reload}>
          {t("log.refresh")}
        </button>
      </div>
      <ErrorBanner error={error} />
      {!data ? (
        error ? null : <Loading />
      ) : data.items.length === 0 ? (
        <p className="field-hint">{t("log.empty")}</p>
      ) : (
        <div className="table-scroll">
          <table className="data-table data-table-compact">
            <caption className="visually-hidden">{t("log.title")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("log.when")}</th>
                <th scope="col">{t("log.kind")}</th>
                <th scope="col">{t("log.document")}</th>
                <th scope="col">GSTIN</th>
                <th scope="col">{t("log.status")}</th>
                <th scope="col">{t("log.detail")}</th>
                <th scope="col" className="num">
                  {t("log.ms")}
                </th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((d) => (
                <tr key={d.id}>
                  <td data-label={t("log.when")}>
                    {dates.dateTime(d.created_at)}
                    <span className="cell-meta"><Person id={d.created_by} /></span>
                  </td>
                  <td data-label={t("log.kind")}>{t(`log.kinds.${d.kind}`)}</td>
                  <td data-label={t("log.document")}>
                    {d.document_id && d.document_number ? (
                      <Link className="link code" href={d.document_type === "dispatch" ? `/app/dispatches/${d.document_id}` : `/app/sales-invoices/${d.document_id}`}>
                        {d.document_number}
                      </Link>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td data-label="GSTIN">
                    <span className="code">{d.gstin}</span>
                    <span className="cell-meta">
                      {d.provider} · {d.mode}
                    </span>
                  </td>
                  <td data-label={t("log.status")}>
                    <span className={d.status === "sent" ? undefined : "text-danger"}>{t(`log.statuses.${d.status}`)}</span>
                  </td>
                  <td data-label={t("log.detail")}>
                    {d.error ? (
                      <span>
                        <span className="code">{d.error.code}</span> {d.error.detail}
                      </span>
                    ) : d.result ? (
                      <span className="code text-break">{Object.values(d.result).filter((v) => typeof v === "string" || typeof v === "number").join(" · ")}</span>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td data-label={t("log.ms")} className="num">
                    {d.duration_ms ?? "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
