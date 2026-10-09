"use client";

import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { api, type Paged } from "@/lib/api";
import { IconButton } from "../IconButton";
import { StatusIcon } from "../StatusIcon";
import { NoMatches, TableHead, useTableQuery, type HeadColumn } from "../table/DataTable";
import { parseValue } from "../scan/parse";
import { ScanInput } from "../scan/ScanInput";
import { editableQty, useAction, useDates, useDocument, useLoad, useQty } from "./data";
import { DocFrame } from "./DocFrame";
import { DocList } from "./DocList";
import { useIdentity } from "./ItemQr";
import { DocLink, SkuLink, TraceLink } from "./StockLinks";
import { QC_REASONS, type Decision, type Inspection, type InspectionLine, type StockItemHit, type WorkflowSettings } from "./types";
import { ActedBy, ConfirmButton, ErrorBanner, Facts, Loading, Pager, Person, StatusCell } from "./ui";

const BASE = "workflow/v1/inspections";
const LINE_PAGE = 100;
const RESULTS = ["pending", "passed", "failed", "partial"] as const;

function resultOf(line: InspectionLine): (typeof RESULTS)[number] {
  if (line.passed_quantity === null) return "pending";
  if (Number(line.failed_quantity) === 0) return "passed";
  return Number(line.passed_quantity) === 0 ? "failed" : "partial";
}

/** The stock code a scan stands for: a label's QR (``wms://item/P-1``) or a typed/1D code. */
function scannedCode(raw: string): string | null {
  return parseValue(raw)?.code ?? null;
}

export function InspectionsList() {
  const t = useTranslations("ops.qc");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  const router = useRouter();
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  async function find(raw: string) {
    const scanned = scannedCode(raw);
    setError(null);
    if (!scanned) {
      setNote(t("scanInvalid"));
      return;
    }
    setBusy(true);
    try {
      const open = await api<Paged<Inspection>>(BASE, { query: { code: scanned, status: "open", limit: 2 } });
      if (open.total === 1) {
        router.push(`/app/qc/${open.items[0]!.id}?code=${encodeURIComponent(scanned)}`);
        return;
      }
      setCode(scanned);
      setNote(open.total === 0 ? t("scanNoneOpen", { code: scanned }) : t("scanMany", { code: scanned, count: open.total }));
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="receipt-scan">
        <ScanInput label={t("scanFind")} hint={t("scanFindHint")} busy={busy} onScan={(raw) => void find(raw)} />
        <ErrorBanner error={error} />
        {note ? (
          <p className="banner banner-info" role="status">
            {note}{" "}
            {code ? (
              <button
                type="button"
                className="button button-secondary button-small"
                onClick={() => {
                  setCode("");
                  setNote(null);
                }}
              >
                {t("scanClear")}
              </button>
            ) : null}
          </p>
        ) : null}
      </div>
      <DocList<Inspection>
      key={code}
      resource={BASE}
      query={code ? { code } : undefined}
      label={t("list")}
      statuses={["open", "posting", "completed", "cancelled"]}
      initialStatus={code ? "" : "open"}
      searchLabel={t("search")}
      empty={{ title: t("emptyTitle"), body: t("emptyBody") }}
      href={(r) => `/app/qc/${r.id}`}
      number={(r) => r.number}
      columns={[
        { key: "number", label: tc("number"), render: (r) => r.number },
        { key: "status", label: tc("status"), render: (r) => <StatusCell status={r.status} /> },
        { key: "source", label: t("source"), render: (r) => <span className="code">{r.source_number}</span> },
        { key: "facility", label: tc("facility"), render: (r) => <span className="code">{r.facility_code}</span> },
        { key: "progress", label: t("progress"), render: (r) => t("decidedOf", { decided: r.decided_count, total: r.line_count }), filter: { kind: "number" } },
        { key: "created", label: tc("created"), render: (r) => dates.dateTime(r.created_at), filter: { kind: "date" } },
      ]}
    />
    </>
  );
}

export function InspectionView({
  id,
  userId,
  canDecide,
  initialCode = "",
}: {
  id: string;
  userId: string;
  canDecide: boolean;
  initialCode?: string;
}) {
  const t = useTranslations("ops.qc");
  const td = useTranslations("ops.doc");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  const { data: doc, setData, error, reload, waiting } = useDocument<Inspection>(`${BASE}/${id}`);
  const { data: settings } = useLoad<WorkflowSettings>("workflow/v1/settings");
  const [linesVersion, setLinesVersion] = useState(0);
  const [showAudit, setShowAudit] = useState(false);
  const done = useCallback(
    (next: Inspection) => {
      setData(next);
      setLinesVersion((n) => n + 1);
    },
    [setData],
  );
  const action = useAction<Inspection>(done);

  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!doc) return <Loading />;

  const ownStock = Boolean(settings?.qc_by_other_user) && doc.source_actor === userId;
  const open = doc.status === "open";
  const may = canDecide && open && !ownStock;
  const undecided = doc.line_count - doc.decided_count;

  const actions = may ? (
    <>
      <ConfirmButton
        label={t("complete")}
        title={t("completeTitle", { number: doc.number })}
        body={t("completeBody")}
        disabled={undecided > 0}
        busy={action.busy === "complete"}
        onConfirm={() => action.run("complete", `${BASE}/${doc.id}/complete`, undefined, doc.version)}
      />
      <ConfirmButton
        label={td("cancel")}
        title={td("cancelTitle", { number: doc.number })}
        body={t("cancelBody")}
        danger
        busy={action.busy === "cancel"}
        onConfirm={() => action.run("cancel", `${BASE}/${doc.id}/cancel`, undefined, doc.version)}
      />
    </>
  ) : null;

  return (
    <DocFrame
      back={{ href: "/app/qc", label: t("back") }}
      title={doc.number}
      status={doc.status}
      waiting={waiting}
      lastError={doc.last_error}
      actionError={action.error}
      actions={actions}
    >
      {ownStock && open ? (
        <p className="banner banner-warning" role="note">
          {t("ownStock")}
        </p>
      ) : null}
      <Facts
        items={[
          [t("source"), <DocLink key="s" type={doc.source_type} id={doc.source_id} number={doc.source_number} />],
          [tc("facility"), <span key="f" className="code">{doc.facility_code}</span>],
          [t("progress"), t("decidedOf", { decided: doc.decided_count, total: doc.line_count })],
          [tc("created"), dates.dateTime(doc.created_at)],
          [t("completedAt"), <ActedBy key="d" id={doc.completed_by} at={doc.completed_at} date={dates.dateTime} />],
        ]}
      />
      {may && undecided > 0 ? <BulkDecide doc={doc} count={undecided} run={action.run} busy={action.busy} /> : null}
      <Lines doc={doc} version={linesVersion} may={may} onDecided={done} initialCode={initialCode} />
      <div className="form-actions">
        <button type="button" className="button button-secondary" aria-expanded={showAudit} onClick={() => setShowAudit((v) => !v)}>
          {showAudit ? t("hideAudit") : t("showAudit")}
        </button>
      </div>
      {showAudit ? <Audit id={doc.id} version={linesVersion} /> : null}
    </DocFrame>
  );
}

function BulkDecide({
  doc,
  count,
  run,
  busy,
}: {
  doc: Inspection;
  count: number;
  run: (name: string, path: string, body?: unknown, version?: number) => Promise<boolean>;
  busy: string | null;
}) {
  const t = useTranslations("ops.qc");
  const [failing, setFailing] = useState(false);
  return (
    <section className="settings-section" aria-labelledby="bulk-title">
      <h3 id="bulk-title" className="section-title">
        {t("bulkTitle")}
      </h3>
      <p className="field-hint">{t("bulkHint", { count })}</p>
      <div className="row-actions">
        <ConfirmButton
          label={t("passRemaining", { count })}
          title={t("passRemaining", { count })}
          body={t("passRemainingBody", { count })}
          busy={busy === "bulk"}
          onConfirm={() => run("bulk", `${BASE}/${doc.id}/decide-remaining`, { decision: "pass", expected_count: count }, doc.version)}
        />
        <button type="button" className="button button-secondary" onClick={() => setFailing(true)}>
          {t("failRemaining", { count })}
        </button>
      </div>
      <FailDialog
        open={failing}
        title={t("failRemaining", { count })}
        quantity={null}
        onClose={() => setFailing(false)}
        onSubmit={async ({ reason_code, notes }) => {
          const ok = await run(
            "bulk",
            `${BASE}/${doc.id}/decide-remaining`,
            { decision: "fail", expected_count: count, reason_code, notes },
            doc.version,
          );
          if (ok) setFailing(false);
        }}
      />
    </section>
  );
}

function Lines({
  doc,
  version,
  may,
  onDecided,
  initialCode,
}: {
  doc: Inspection;
  version: number;
  may: boolean;
  onDecided: (d: Inspection) => void;
  initialCode: string;
}) {
  const t = useTranslations("ops.qc");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  const [q, setQ] = useState(initialCode);
  const [scanNote, setScanNote] = useState<string | null>(null);
  const [failing, setFailing] = useState<InspectionLine | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [page, setPage] = useState<Paged<InspectionLine> | null>(null);
  const columns = useMemo<HeadColumn[]>(
    () => [
      { key: "line", label: "#", sort: true, filter: { kind: "number" } },
      { key: "code", label: tc("code"), sort: true, filter: { kind: "text" } },
      { key: "sku", label: tc("sku"), sort: true, filter: { kind: "text" } },
      {
        key: "result",
        label: t("result"),
        sort: true,
        filter: { kind: "select", options: RESULTS.map((r) => ({ value: r, label: t(`results.${r}`) })) },
      },
      { key: "quantity", label: tc("quantity"), sort: true, filter: { kind: "number" } },
      { key: "passed", label: t("passed"), sort: true, filter: { kind: "number" } },
      { key: "failed", label: t("failed"), sort: true, filter: { kind: "number" } },
    ],
    [t, tc],
  );
  const table = useTableQuery({ columns, pageSize: LINE_PAGE, resetKey: q.trim() });
  const queryKey = JSON.stringify({ q: q.trim(), ...table.params });

  useEffect(() => {
    const controller = new AbortController();
    api<Paged<InspectionLine>>(`${BASE}/${doc.id}/lines`, {
      query: JSON.parse(queryKey) as Record<string, string>,
      signal: controller.signal,
    })
      .then(setPage)
      .catch((failure: unknown) => {
        if (!(failure instanceof DOMException)) setError(failure);
      });
    return () => controller.abort();
  }, [doc.id, queryKey, version]);

  const identity = useIdentity();
  const { data: brought } = useLoad<Paged<StockItemHit>>("inventory/v1/stock-items", { document_id: doc.source_id, limit: 200 });
  const items = useMemo(() => new Map((brought?.items ?? []).map((i) => [i.stock_item_id, i])), [brought]);

  async function decide(line: InspectionLine, passed: string, failed: string, reason_code: string | null, notes: string | null) {
    setError(null);
    try {
      const next = await api<Inspection>(`${BASE}/${doc.id}/decisions`, {
        method: "PUT",
        body: { lines: [{ line_no: line.line_no, passed_quantity: passed, failed_quantity: failed, reason_code, notes }] },
        version: doc.version,
      });
      onDecided(next);
      return true;
    } catch (failure) {
      setError(failure);
      return false;
    }
  }

  return (
    <section className="resource" aria-label={tc("lines")}>
      <div className="receipt-scan">
        <ScanInput
          label={t("scanLine")}
          hint={t("scanLineHint")}
          onScan={(raw) => {
            const code = scannedCode(raw);
            setScanNote(code ? null : t("scanInvalid"));
            if (!code) return;
            setQ(code);
            table.setFilter("result", "");
          }}
        />
        {scanNote ? (
          <p className="banner banner-warning" role="status">
            {scanNote}
          </p>
        ) : null}
      </div>
      <div className="toolbar">
        <label className="field-inline toolbar-search">
          <span className="visually-hidden">{t("searchCode")}</span>
          <input
            type="search"
            className="input"
            placeholder={t("searchCode")}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
      </div>
      <ErrorBanner error={error} />
      {page === null ? (
        <Loading />
      ) : (
        <>
          <div className="table-scroll">
          <table className="data-table">
            <caption className="visually-hidden">{tc("lines")}</caption>
            <TableHead columns={columns} query={table} trail={may ? <span className="visually-hidden">{tc("actions")}</span> : undefined} />
            <tbody>
              {page.items.length === 0 ? <NoMatches span={columns.length + (may ? 1 : 0)} query={table} /> : null}
              {page.items.map((line) => (
                <tr key={line.line_no}>
                  <td data-label="#">{line.line_no}</td>
                  <td data-label={tc("code")}>
                    <TraceLink id={line.stock_item_id} code={line.code} />
                    {items.get(line.stock_item_id) ? <span className="cell-meta">{identity(items.get(line.stock_item_id)!)}</span> : null}
                    <span className="cell-meta">
                      {t("source")} <DocLink type={doc.source_type} id={doc.source_id} number={doc.source_number} />
                    </span>
                  </td>
                  <td data-label={tc("sku")}>
                    <SkuLink id={line.sku_id} code={line.sku_code} />
                  </td>
                  <td data-label={t("result")}>
                    <StatusIcon status={resultOf(line)} label={t(`results.${resultOf(line)}`)} />
                  </td>
                  <td data-label={tc("quantity")}>{qty(line.quantity)}</td>
                  <td data-label={t("passed")}>{qty(line.passed_quantity)}</td>
                  <td data-label={t("failed")}>
                    {qty(line.failed_quantity)}
                    {line.reason_code ? <span className="cell-meta">{t(`reasons.${line.reason_code}` as never)}</span> : null}
                  </td>
                  {may ? (
                    <td className="row-actions">
                      <IconButton icon="check" label={t("passLine", { code: line.code })} onClick={() => void decide(line, line.quantity, "0", null, null)} />
                      <IconButton icon="close" label={t("failLine", { code: line.code })} onClick={() => setFailing(line)} />
                    </td>
                  ) : null}
                </tr>
              ))}
            </tbody>
          </table>
          </div>
          <Pager total={page.total} offset={table.offset} size={table.size} onChange={table.setOffset} onSize={table.setSize} />
        </>
      )}
      <FailDialog
        open={failing !== null}
        title={failing ? t("failLine", { code: failing.code }) : ""}
        quantity={failing?.quantity ?? null}
        onClose={() => setFailing(null)}
        onSubmit={async ({ reason_code, notes, failed }) => {
          if (!failing) return;
          const total = Number(failing.quantity);
          const failedQty = failed ?? failing.quantity;
          const passed = String(Number((total - Number(failedQty)).toFixed(6)));
          if (await decide(failing, passed, failedQty, reason_code, notes)) setFailing(null);
        }}
      />
    </section>
  );
}

interface FailValues {
  reason_code: string;
  notes: string | null;
  failed: string | null;
}

/** Reason (fixed list; "other" needs notes) and, for one line, how much failed (the rest passes). */
function FailDialog({
  open,
  title,
  quantity,
  onClose,
  onSubmit,
}: {
  open: boolean;
  title: string;
  quantity: string | null;
  onClose: () => void;
  onSubmit: (v: FailValues) => Promise<void>;
}) {
  const t = useTranslations("ops.qc");
  const tcc = useTranslations("catalog.common");
  const qty = useQty();
  const ref = useRef<HTMLDialogElement>(null);
  const ids = { title: useId(), reason: useId(), notes: useId(), qty: useId() };
  const [reason, setReason] = useState("");
  const [notes, setNotes] = useState("");
  const [failed, setFailed] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      setReason("");
      setNotes("");
      setFailed(quantity === null ? "" : editableQty(quantity));
      dialog.showModal();
    } else if (!open && dialog.open) dialog.close();
  }, [open, quantity]);

  const failedOk = quantity === null || (Number(failed) > 0 && Number(failed) <= Number(quantity));

  return (
    <dialog ref={ref} className="dialog" aria-labelledby={ids.title} onClose={onClose}>
      <form
        className="dialog-form"
        onSubmit={(e) => {
          e.preventDefault();
          setBusy(true);
          void onSubmit({ reason_code: reason, notes: notes.trim() || null, failed: quantity === null ? null : failed.trim() }).finally(() =>
            setBusy(false),
          );
        }}
      >
        <div className="dialog-head">
          <h2 id={ids.title} className="dialog-title">
            {title}
          </h2>
        </div>
        <div className="dialog-body">
          <div className="field">
            <label htmlFor={ids.reason} className="field-label">
              {t("reason")}
              <span aria-hidden="true"> *</span>
            </label>
            <select id={ids.reason} className="select" required value={reason} onChange={(e) => setReason(e.target.value)}>
              <option value="">—</option>
              {QC_REASONS.map((r) => (
                <option key={r} value={r}>
                  {t(`reasons.${r}`)}
                </option>
              ))}
            </select>
          </div>
          {quantity !== null ? (
            <div className="field">
              <label htmlFor={ids.qty} className="field-label">
                {t("failedQuantity")}
              </label>
              <input
                id={ids.qty}
                className="input"
                inputMode="decimal"
                required
                value={failed}
                aria-invalid={!failedOk || undefined}
                aria-describedby={`${ids.qty}-hint`}
                onChange={(e) => setFailed(e.target.value)}
              />
              <p id={`${ids.qty}-hint`} className="field-hint">
                {t("failedQuantityHint", { quantity: qty(quantity) })}
              </p>
            </div>
          ) : null}
          <div className="field">
            <label htmlFor={ids.notes} className="field-label">
              {t("notes")}
              {reason === "other" ? <span aria-hidden="true"> *</span> : null}
            </label>
            <textarea
              id={ids.notes}
              className="input"
              rows={3}
              maxLength={2000}
              required={reason === "other"}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          </div>
        </div>
        <div className="dialog-actions">
          <button type="button" className="button button-secondary" onClick={onClose}>
            {tcc("cancel")}
          </button>
          <button type="submit" className="button button-danger" disabled={busy || !failedOk} aria-busy={busy || undefined}>
            {t("fail")}
          </button>
        </div>
      </form>
    </dialog>
  );
}

function Audit({ id, version }: { id: string; version: number }) {
  const t = useTranslations("ops.qc");
  const qty = useQty();
  const dates = useDates();
  const { data, error, reload } = useLoad<Decision[]>(`${BASE}/${id}/decisions`, { v: version });
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  return (
    <table className="data-table">
      <caption className="section-title">{t("audit")}</caption>
      <thead>
        <tr>
          <th scope="col">{t("when")}</th>
          <th scope="col">#</th>
          <th scope="col">{t("passed")}</th>
          <th scope="col">{t("failed")}</th>
          <th scope="col">{t("via")}</th>
          <th scope="col">{t("by")}</th>
        </tr>
      </thead>
      <tbody>
        {data.map((d, n) => (
          <tr key={`${d.line_no}-${n}`}>
            <td data-label={t("when")}>{dates.dateTime(d.decided_at)}</td>
            <td data-label="#">{d.line_no}</td>
            <td data-label={t("passed")}>{qty(d.passed_quantity)}</td>
            <td data-label={t("failed")}>
              {qty(d.failed_quantity)}
              {d.reason_code ? <span className="cell-meta">{t(`reasons.${d.reason_code}` as never)}</span> : null}
              {d.notes ? <span className="cell-meta">{d.notes}</span> : null}
            </td>
            <td data-label={t("via")}>{t(`viaKinds.${d.via}`)}</td>
            <td data-label={t("by")}>
              <Person id={d.decided_by} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
