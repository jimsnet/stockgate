"use client";

import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { api, type Paged } from "@/lib/api";
import { IconButton } from "../IconButton";
import { editableQty, useAction, useDates, useDocument, useLoad, usePlaces, useQty } from "./data";
import { DocFrame } from "./DocFrame";
import { DocList } from "./DocList";
import { SkuLink, StockCodeLink } from "./StockLinks";
import { CORRECTION_REASONS, type Correction, type CorrectionReason, type StockRow, type WorkflowSettings } from "./types";
import { ActedBy, ConfirmButton, ErrorBanner, Facts, facilityOption, Loading, Picker, StatusCell, type Option } from "./ui";

const BASE = "workflow/v1/corrections";
const QTY = /^\d{1,12}(\.\d{1,6})?$/;

export function CorrectionsList({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("ops.corrections");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  return (
    <DocList<Correction>
      resource={BASE}
      label={t("list")}
      statuses={["draft", "submitted", "posting", "posted", "rejected", "cancelled"]}
      searchLabel={t("search")}
      empty={{ title: t("emptyTitle"), body: t("emptyBody") }}
      create={canWrite ? { href: "/app/corrections/new", label: t("new") } : undefined}
      href={(r) => `/app/corrections/${r.id}`}
      number={(r) => r.number}
      columns={[
        { key: "number", label: tc("number"), render: (r) => r.number },
        { key: "status", label: tc("status"), render: (r) => <StatusCell status={r.status} /> },
        { key: "facility", label: tc("facility"), render: (r) => <span className="code">{r.facility_code}</span> },
        {
          key: "reason",
          label: t("reason"),
          render: (r) => t(`reasons.${r.reason_code}`),
          filter: { kind: "select", options: CORRECTION_REASONS.map((k) => ({ value: k, label: t(`reasons.${k}`) })) },
        },
        {
          key: "lines",
          label: tc("lines"),
          render: (r) => (
            <>
              {r.line_count}
              <span className="cell-meta">{t("upDown", { up: r.increase_lines, down: r.decrease_lines })}</span>
            </>
          ),
          filter: { kind: "number" },
        },
        { key: "created", label: tc("created"), render: (r) => dates.dateTime(r.created_at), filter: { kind: "date" } },
        { key: "posted", label: t("postedAt"), render: (r) => dates.dateTime(r.posted_at), filter: { kind: "date" } },
      ]}
    />
  );
}

/** One stock position being counted; `counted` is typed text until saved. */
interface Line {
  key: string;
  stock_item_id: string;
  code: string;
  sku_id: string;
  sku_code: string;
  uom_code: string | null;
  facility_id: string;
  store_id: string;
  qc_status: "pending" | "passed" | "failed";
  expected: string;
  counted: string;
}

interface Draft {
  facility: Option | null;
  reason_code: CorrectionReason;
  notes: string;
  lines: Line[];
}

const positionKey = (l: { stock_item_id: string; facility_id: string; store_id: string; qc_status: string }) =>
  `${l.stock_item_id}|${l.facility_id}|${l.store_id}|${l.qc_status}`;

const fromStock = (s: StockRow): Line => ({
  key: positionKey(s),
  stock_item_id: s.stock_item_id,
  code: s.code,
  sku_id: s.sku_id,
  sku_code: s.sku_code,
  uom_code: null,
  facility_id: s.facility_id,
  store_id: s.store_id,
  qc_status: s.qc_status,
  expected: editableQty(s.quantity),
  counted: editableQty(s.quantity),
});

const toDraft = (c: Correction): Draft => ({
  facility: { id: c.facility_id, label: c.facility_code },
  reason_code: c.reason_code,
  notes: c.notes ?? "",
  lines: (c.lines ?? []).map((l) => ({
    key: positionKey(l),
    stock_item_id: l.stock_item_id,
    code: l.code,
    sku_id: l.sku_id,
    sku_code: l.sku_code,
    uom_code: l.uom_code,
    facility_id: l.facility_id,
    store_id: l.store_id,
    qc_status: l.qc_status,
    expected: editableQty(l.expected),
    counted: editableQty(l.counted),
  })),
});

const toBody = (d: Draft) => ({
  facility_id: d.facility?.id,
  reason_code: d.reason_code,
  notes: d.notes.trim() || null,
  lines: d.lines.map((l) => ({
    stock_item_id: l.stock_item_id,
    code: l.code,
    sku_id: l.sku_id,
    facility_id: l.facility_id,
    store_id: l.store_id,
    qc_status: l.qc_status,
    expected: l.expected,
    counted: l.counted.trim(),
  })),
});

/** counted − expected, rounded to the 6 stored decimals; null while the input is not a quantity. */
function difference(expected: string, counted: string): number | null {
  if (!QTY.test(counted.trim())) return null;
  return Math.round((Number(counted.trim()) - Number(expected)) * 1e6) / 1e6;
}

function Difference({ value, uom }: { value: number | null; uom?: string | null }) {
  const qty = useQty();
  if (value === null) return <>—</>;
  const tone = value > 0 ? "badge-ok" : value < 0 ? "badge-danger" : "badge-muted";
  return (
    <span className={`badge ${tone}`}>
      {value > 0 ? "+" : ""}
      {qty(value)}
      {uom ? ` ${uom}` : ""}
    </span>
  );
}

/** A new correction opened from an inventory row: that facility, searched by code, the row added. */
export interface Prefill {
  facility: string | null;
  code: string;
  holding: string | null;
}

const NO_PREFILL: Prefill = { facility: null, code: "", holding: null };

interface ViewProps {
  id: string;
  userId: string;
  canWrite: boolean;
  canApprove: boolean;
  prefill?: Prefill;
}

export function CorrectionView({ id, userId, canWrite, canApprove, prefill = NO_PREFILL }: ViewProps) {
  const isNew = id === "new";
  const { data, setData, error, reload, waiting } = useDocument<Correction>(isNew ? null : `${BASE}/${id}`);
  const { data: settings } = useLoad<WorkflowSettings>("workflow/v1/settings");
  if (isNew) return <CorrectionEditor correction={null} onSaved={() => undefined} actions={null} prefill={prefill} />;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const actions = <CorrectionActions correction={data} onChange={setData} userId={userId} canWrite={canWrite} canApprove={canApprove} settings={settings} />;
  if (data.status === "draft" && canWrite) return <CorrectionEditor correction={data} onSaved={setData} actions={actions} />;
  const ownApproval = data.status === "submitted" && canApprove && data.created_by === userId && settings !== null && !settings.allow_self_approval;
  return <CorrectionDetail correction={data} waiting={waiting} actions={canWrite || canApprove ? actions : null} ownApproval={ownApproval} />;
}

function CorrectionActions({
  correction,
  onChange,
  userId,
  canWrite,
  canApprove,
  settings,
}: {
  correction: Correction;
  onChange: (c: Correction) => void;
  userId: string;
  canWrite: boolean;
  canApprove: boolean;
  settings: WorkflowSettings | null;
}) {
  const t = useTranslations("ops.corrections");
  const td = useTranslations("ops.doc");
  const action = useAction<Correction>(onChange);
  const go = (name: string, body?: unknown) => action.run(name, `${BASE}/${correction.id}/${name}`, body, correction.version);
  const s = correction.status;
  const mine = correction.created_by === userId;
  const own = mine && settings !== null && !settings.allow_self_approval;
  return (
    <>
      {s === "draft" && canWrite ? (
        <ConfirmButton
          label={t("submit")}
          title={t("submitTitle", { number: correction.number })}
          body={t("submitBody")}
          disabled={correction.line_count === 0}
          busy={action.busy === "submit"}
          onConfirm={() => go("submit")}
        />
      ) : null}
      {s === "submitted" && canApprove ? (
        <>
          <ConfirmButton
            label={t("approve")}
            title={t("approveTitle", { number: correction.number })}
            body={own ? t("ownCorrection") : t("approveBody")}
            disabled={own}
            busy={action.busy === "approve"}
            onConfirm={() => go("approve")}
          />
          <RejectButton number={correction.number} busy={action.busy === "reject"} onReject={(note) => go("reject", { note })} />
        </>
      ) : null}
      {s === "submitted" && canWrite && mine ? (
        <ConfirmButton
          label={t("withdraw")}
          title={t("withdrawTitle", { number: correction.number })}
          body={t("withdrawBody")}
          className="button button-secondary"
          busy={action.busy === "withdraw"}
          onConfirm={() => go("withdraw")}
        />
      ) : null}
      {(s === "draft" || s === "submitted") && canWrite ? (
        <ConfirmButton
          label={td("cancel")}
          title={td("cancelTitle", { number: correction.number })}
          body={td("cancelBody")}
          danger
          busy={action.busy === "cancel"}
          onConfirm={() => go("cancel")}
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

/** Reject with a note the author will read (native modal, like ConfirmButton). */
function RejectButton({ number, busy, onReject }: { number: string; busy: boolean; onReject: (note: string) => Promise<unknown> }) {
  const t = useTranslations("ops.corrections");
  const tc = useTranslations("catalog.common");
  const ref = useRef<HTMLDialogElement>(null);
  const ids = { title: useId(), note: useId() };
  const [note, setNote] = useState("");
  return (
    <>
      <button type="button" className="button button-secondary" disabled={busy} aria-busy={busy || undefined} onClick={() => ref.current?.showModal()}>
        {t("reject")}
      </button>
      <dialog ref={ref} className="dialog" aria-labelledby={ids.title}>
        <form
          className="dialog-form"
          onSubmit={(e) => {
            e.preventDefault();
            ref.current?.close();
            void onReject(note.trim()).then((done) => (done ? setNote("") : undefined));
          }}
        >
          <div className="dialog-head">
            <h2 id={ids.title} className="dialog-title">
              {t("rejectTitle", { number })}
            </h2>
          </div>
          <div className="dialog-body">
            <div className="field">
              <label htmlFor={ids.note} className="field-label">
                {t("rejectNote")}
                <span aria-hidden="true"> *</span>
              </label>
              <textarea id={ids.note} className="input" rows={3} maxLength={200} required value={note} onChange={(e) => setNote(e.target.value)} />
            </div>
          </div>
          <div className="dialog-actions">
            <button type="button" className="button button-secondary" onClick={() => ref.current?.close()}>
              {tc("cancel")}
            </button>
            <button type="submit" className="button button-danger" disabled={!note.trim()}>
              {t("reject")}
            </button>
          </div>
        </form>
      </dialog>
    </>
  );
}

function CorrectionEditor({
  correction,
  onSaved,
  actions,
  prefill = NO_PREFILL,
}: {
  correction: Correction | null;
  onSaved: (c: Correction) => void;
  actions: React.ReactNode;
  prefill?: Prefill;
}) {
  const t = useTranslations("ops.corrections");
  const td = useTranslations("ops.doc");
  const router = useRouter();
  const ids = { reason: useId(), notes: useId() };
  const startFacility = correction === null ? prefill.facility : null;
  const initial = useMemo<Draft>(
    () =>
      correction
        ? toDraft(correction)
        : { facility: startFacility ? { id: startFacility, label: "…" } : null, reason_code: "count_difference", notes: "", lines: [] },
    [correction, startFacility],
  );
  const [draft, setDraft] = useState<Draft | null>(null);
  const current = draft ?? initial;
  const update = (patch: Partial<Draft>) => setDraft((d) => ({ ...(d ?? initial), ...patch }));
  const setLines = (apply: (lines: Line[]) => Line[]) => setDraft((d) => ({ ...(d ?? initial), lines: apply((d ?? initial).lines) }));
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const dirty = correction === null || JSON.stringify(toBody(current)) !== JSON.stringify(toBody(initial));
  const invalid = current.lines.some((l) => !QTY.test(l.counted.trim()));

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      if (correction === null) {
        const created = await api<Correction>(BASE, { method: "POST", body: toBody(current) });
        router.replace(`/app/corrections/${created.id}`);
      } else {
        onSaved(await api<Correction>(`${BASE}/${correction.id}`, { method: "PUT", body: toBody(current), version: correction.version }));
        setDraft(null);
      }
    } catch (failure) {
      setSaveError(failure);
    } finally {
      setSaving(false);
    }
  }

  return (
    <DocFrame
      back={{ href: "/app/corrections", label: t("back") }}
      title={correction?.number ?? t("new")}
      status={correction?.status}
      lastError={correction?.last_error}
      actions={dirty ? null : actions}
    >
      {correction?.review_note ? <ReviewNote note={correction.review_note} /> : null}
      {dirty && correction ? <p className="field-hint">{td("saveFirst")}</p> : null}
      <form className="doc-form" onSubmit={(e) => void save(e)}>
        <ErrorBanner error={saveError} />
        <div className="form-grid">
          <Picker
            label={t("facility")}
            hint={t("facilityHint")}
            value={current.facility}
            required
            resource="catalog/v1/facilities"
            toOption={facilityOption}
            onChange={(facility) => update({ facility, lines: facility?.id === current.facility?.id ? current.lines : [] })}
          />
          <div className="field">
            <label htmlFor={ids.reason} className="field-label">
              {t("reason")}
              <span aria-hidden="true"> *</span>
            </label>
            <select id={ids.reason} className="select" value={current.reason_code} onChange={(e) => update({ reason_code: e.target.value as CorrectionReason })}>
              {CORRECTION_REASONS.map((r) => (
                <option key={r} value={r}>
                  {t(`reasons.${r}`)}
                </option>
              ))}
            </select>
          </div>
          <div className="field field-row">
            <label htmlFor={ids.notes} className="field-label">
              {t("notes")}
              {current.reason_code === "other" ? <span aria-hidden="true"> *</span> : null}
            </label>
            <textarea
              id={ids.notes}
              className="input"
              rows={2}
              maxLength={2000}
              required={current.reason_code === "other"}
              value={current.notes}
              onChange={(e) => update({ notes: e.target.value })}
            />
          </div>
        </div>
        {current.facility ? (
          <StockFinder
            facilityId={current.facility.id}
            added={new Set(current.lines.map((l) => l.key))}
            initialCode={correction === null ? prefill.code : ""}
            autoAdd={correction === null ? prefill.holding : null}
            onAdd={(row) => setLines((lines) => (lines.some((l) => l.key === positionKey(row)) ? lines : [...lines, fromStock(row)]))}
          />
        ) : (
          <p className="field-hint">{t("pickFacilityFirst")}</p>
        )}
        <CountTable lines={current.lines} onChange={setLines} />
        <div className="form-actions">
          <button type="submit" className="button button-primary" disabled={saving || !dirty || invalid || !current.facility} aria-busy={saving || undefined}>
            {saving ? td("saving") : td("saveDraft")}
          </button>
        </div>
      </form>
    </DocFrame>
  );
}

/** Search (or scan) stock in the facility and add positions to count. */
function StockFinder({
  facilityId,
  added,
  initialCode,
  autoAdd,
  onAdd,
}: {
  facilityId: string;
  added: Set<string>;
  initialCode: string;
  autoAdd: string | null;
  onAdd: (row: StockRow) => void;
}) {
  const t = useTranslations("ops.corrections");
  const ti = useTranslations("ops.inventory");
  const qty = useQty();
  const places = usePlaces();
  const id = useId();
  const [text, setText] = useState(initialCode);
  const [search, setSearch] = useState(initialCode);
  useEffect(() => {
    const timer = setTimeout(() => setSearch(text.trim()), 300);
    return () => clearTimeout(timer);
  }, [text]);
  const { data, error } = useLoad<Paged<StockRow>>(search ? "inventory/v1/stock" : null, { facility_id: [facilityId], q: search, limit: 20 });
  const rows = search ? (data?.items ?? []) : [];
  const auto = useRef(autoAdd);
  useEffect(() => {
    if (!auto.current || !data) return;
    const hit = data.items.find((r) => r.holding_id === auto.current);
    auto.current = null;
    if (hit) onAdd(hit);
  }, [data, onAdd]);

  return (
    <section className="stock-finder" aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`} className="section-title">
        {t("addStock")}
      </h3>
      <label htmlFor={id} className="field-label">
        {t("findLabel")}
      </label>
      <input
        id={id}
        type="search"
        className="input input-code"
        autoComplete="off"
        spellCheck={false}
        placeholder={t("findPlaceholder")}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== "Enter") return;
          e.preventDefault();
          const exact = rows.filter((r) => r.code.toUpperCase() === text.trim().toUpperCase() && !added.has(positionKey(r)));
          if (exact.length === 1) {
            onAdd(exact[0]!);
            setText("");
          } else setSearch(text.trim());
        }}
      />
      <p className="field-hint">{t("findHint")}</p>
      <ErrorBanner error={error} />
      {search && data && rows.length === 0 ? <p className="field-hint">{t("noStock")}</p> : null}
      {rows.length > 0 ? (
        <div className="table-scroll">
          <table className="data-table">
            <caption className="visually-hidden">{t("found")}</caption>
            <thead>
              <tr>
                <th scope="col">{ti("code")}</th>
                <th scope="col">{ti("sku")}</th>
                <th scope="col">{ti("place")}</th>
                <th scope="col">{ti("qcStatus")}</th>
                <th scope="col">{ti("quantity")}</th>
                <th scope="col">
                  <span className="visually-hidden">{t("add")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const listed = added.has(positionKey(r));
                return (
                  <tr key={r.holding_id}>
                    <td data-label={ti("code")} className="code">
                      {r.code}
                    </td>
                    <td data-label={ti("sku")} className="code">
                      {r.sku_code}
                    </td>
                    <td data-label={ti("place")} className="code">
                      {places.facilityCode(r.facility_id)} / {places.storeCode(r.store_id)}
                    </td>
                    <td data-label={ti("qcStatus")}>{ti(`qc.${r.qc_status}`)}</td>
                    <td data-label={ti("quantity")}>
                      {qty(r.quantity)}
                      {Number(r.reserved) > 0 ? <span className="cell-meta">{ti("reservedOf", { quantity: qty(r.reserved) })}</span> : null}
                    </td>
                    <td className="row-actions">
                      <button type="button" className="button button-secondary" disabled={listed} onClick={() => onAdd(r)}>
                        {listed ? t("added") : t("add")}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}

function CountTable({ lines, onChange }: { lines: Line[]; onChange: (apply: (lines: Line[]) => Line[]) => void }) {
  const t = useTranslations("ops.corrections");
  const tc = useTranslations("ops.cols");
  const ti = useTranslations("ops.inventory");
  const qty = useQty();
  const places = usePlaces();
  const id = useId();
  if (lines.length === 0) return <p className="field-hint">{t("noLines")}</p>;
  return (
    <div className="table-scroll">
      <table className="data-table count-table">
        <caption className="section-title">{t("toCount")}</caption>
        <thead>
          <tr>
            <th scope="col">{tc("code")}</th>
            <th scope="col">{tc("sku")}</th>
            <th scope="col">{ti("place")}</th>
            <th scope="col">{ti("qcStatus")}</th>
            <th scope="col">{t("expected")}</th>
            <th scope="col">{t("counted")}</th>
            <th scope="col">{t("difference")}</th>
            <th scope="col">
              <span className="visually-hidden">{t("remove")}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l) => {
            const bad = !QTY.test(l.counted.trim());
            return (
              <tr key={l.key}>
                <td data-label={tc("code")}>
                  <StockCodeLink code={l.code} />
                </td>
                <td data-label={tc("sku")}>
                  <SkuLink id={l.sku_id} code={l.sku_code} />
                </td>
                <td data-label={ti("place")} className="code">
                  {places.facilityCode(l.facility_id)} / {places.storeCode(l.store_id)}
                </td>
                <td data-label={ti("qcStatus")}>{ti(`qc.${l.qc_status}`)}</td>
                <td data-label={t("expected")}>{qty(l.expected)}</td>
                <td data-label={t("counted")}>
                  <label htmlFor={`${id}-${l.key}`} className="visually-hidden">
                    {t("countedOf", { code: l.code })}
                  </label>
                  <input
                    id={`${id}-${l.key}`}
                    className="input input-qty"
                    inputMode="decimal"
                    autoComplete="off"
                    aria-invalid={bad || undefined}
                    value={l.counted}
                    onChange={(e) => onChange((all) => all.map((x) => (x.key === l.key ? { ...x, counted: e.target.value } : x)))}
                  />
                </td>
                <td data-label={t("difference")}>
                  <Difference value={difference(l.expected, l.counted)} uom={l.uom_code} />
                </td>
                <td className="row-actions">
                  <IconButton icon="trash" label={t("removeLine", { code: l.code })} onClick={() => onChange((all) => all.filter((x) => x.key !== l.key))} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function ReviewNote({ note }: { note: string }) {
  const t = useTranslations("ops.corrections");
  return (
    <p className="banner banner-warning" role="note">
      <strong>{t("reviewNote")}</strong> {note}
    </p>
  );
}

function CorrectionDetail({
  correction,
  waiting,
  actions,
  ownApproval,
}: {
  correction: Correction;
  waiting: boolean;
  actions: React.ReactNode;
  ownApproval: boolean;
}) {
  const t = useTranslations("ops.corrections");
  const tc = useTranslations("ops.cols");
  const ti = useTranslations("ops.inventory");
  const td = useTranslations("ops.doc");
  const qty = useQty();
  const dates = useDates();
  const places = usePlaces();
  return (
    <DocFrame
      back={{ href: "/app/corrections", label: t("back") }}
      title={correction.number}
      status={correction.status}
      waiting={waiting}
      lastError={correction.last_error}
      actions={actions}
    >
      {ownApproval ? (
        <p className="banner banner-warning" role="note">
          {t("ownCorrection")}
        </p>
      ) : null}
      {correction.review_note ? <ReviewNote note={correction.review_note} /> : null}
      {correction.last_error?.code === "STOCK_CHANGED" && correction.status === "submitted" ? <p className="field-hint">{t("recountHint")}</p> : null}
      <Facts
        items={[
          [t("facility"), <span key="f" className="code">{correction.facility_code}</span>],
          [t("reason"), t(`reasons.${correction.reason_code}`)],
          [t("notes"), correction.notes ?? "—"],
          [t("submittedAt"), <ActedBy key="s" id={correction.submitted_at ? correction.created_by : null} at={correction.submitted_at} date={dates.dateTime} />],
          correction.rejected_by
            ? [td("rejectedBy"), <ActedBy key="r" id={correction.rejected_by} at={correction.rejected_at} date={dates.dateTime} />]
            : [t("approvedAt"), <ActedBy key="a" id={correction.approved_by} at={correction.approved_at} date={dates.dateTime} />],
          [t("postedAt"), dates.dateTime(correction.posted_at)],
        ]}
      />
      <table className="data-table">
        <caption className="section-title">{tc("lines")}</caption>
        <thead>
          <tr>
            <th scope="col">{tc("code")}</th>
            <th scope="col">{tc("sku")}</th>
            <th scope="col">{ti("place")}</th>
            <th scope="col">{ti("qcStatus")}</th>
            <th scope="col">{t("expected")}</th>
            <th scope="col">{t("counted")}</th>
            <th scope="col">{t("difference")}</th>
          </tr>
        </thead>
        <tbody>
          {(correction.lines ?? []).map((l) => (
            <tr key={l.line_no}>
              <td data-label={tc("code")}>
                <StockCodeLink code={l.code} />
              </td>
              <td data-label={tc("sku")}>
                <SkuLink id={l.sku_id} code={l.sku_code} />
              </td>
              <td data-label={ti("place")} className="code">
                {places.facilityCode(l.facility_id)} / {places.storeCode(l.store_id)}
              </td>
              <td data-label={ti("qcStatus")}>{ti(`qc.${l.qc_status}`)}</td>
              <td data-label={t("expected")}>{qty(l.expected)}</td>
              <td data-label={t("counted")}>{qty(l.counted)}</td>
              <td data-label={t("difference")}>
                <Difference value={Number(l.delta)} uom={l.uom_code} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </DocFrame>
  );
}
