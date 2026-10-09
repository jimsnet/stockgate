"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { api, ApiError, type Paged } from "@/lib/api";
import { Icon } from "../Icon";
import { isQuantity, newKey, useLoad, useOpsError, useQty } from "../ops/data";
import { stockHref } from "../ops/inventoryUrl";
import { DocLink, TraceButton } from "../ops/StockLinks";
import { QC_REASONS, type Resolved, type ResolvedAction, type ScanAction, type ScanResult, type StockRow } from "../ops/types";
import { StatusIcon } from "../StatusIcon";
import { useCamera } from "./camera";
import { parseValue } from "./parse";
import * as queue from "./queue";

export interface Task {
  action: ScanAction;
  /** document worked on; null for QC = the oldest open inspection holding each scanned code */
  id: string | null;
  number: string | null;
}

interface Entry {
  id: number;
  at: Date;
  code: string;
  outcome: "ok" | "queued" | "error";
  text: string;
}

interface Props {
  owner: string;
  canQc: boolean;
  canOperate: boolean;
  initialTask: Task | null;
  initialCode: string | null;
}

const TASK_KEY = "wms.scan.task";
const HISTORY = 25;
const REPLAY_MS = 30_000;

/** Short tone and vibration so the operator knows the outcome without looking. */
function feedback(ok: boolean) {
  try {
    navigator.vibrate?.(ok ? 60 : [80, 60, 80]);
    const audio = new AudioContext();
    const tone = audio.createOscillator();
    const gain = audio.createGain();
    tone.frequency.value = ok ? 880 : 220;
    gain.gain.value = 0.08;
    tone.connect(gain).connect(audio.destination);
    tone.start();
    tone.stop(audio.currentTime + (ok ? 0.08 : 0.25));
    tone.onended = () => void audio.close();
  } catch {
    // no audio (autoplay policy, old browser): the on-screen result is enough
  }
}

export function ScanView({ owner, canQc, canOperate, initialTask, initialCode }: Props) {
  const t = useTranslations("scan");
  const message = useOpsError();
  const qty = useQty();
  const inputRef = useRef<HTMLInputElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const inputId = useId();
  const [value, setValue] = useState("");
  const [task, setTask] = useState<Task | null>(initialTask);
  const [resolved, setResolved] = useState<Resolved | null>(null);
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState<Entry[]>([]);
  const [queued, setQueued] = useState<queue.Queued[]>([]);
  const [online, setOnline] = useState(true);
  const [qc, setQc] = useState<{ decision: "pass" | "fail"; reason: string }>({ decision: "pass", reason: "" });
  const [pickQty, setPickQty] = useState("");
  const seq = useRef(0);

  const log = useCallback((code: string, outcome: Entry["outcome"], text: string) => {
    seq.current += 1;
    setHistory((h) => [{ id: seq.current, at: new Date(), code, outcome, text }, ...h].slice(0, HISTORY));
    feedback(outcome !== "error");
  }, []);

  const refreshQueue = useCallback(async () => {
    try {
      setQueued(await queue.list(owner));
    } catch {
      setQueued([]);
    }
  }, [owner]);

  const flush = useCallback(async () => {
    if (!navigator.onLine) return;
    try {
      const { sent, refused } = await queue.replay(owner);
      if (sent || refused) log("", refused ? "error" : "ok", t("replayed", { sent, refused }));
    } catch {
      // IndexedDB unavailable (private mode): nothing was queued either
    }
    await refreshQueue();
  }, [owner, log, refreshQueue, t]);

  // Restore the task of this tab (a reload keeps it); a task in the URL wins.
  useEffect(() => {
    if (initialTask) return;
    const stored = sessionStorage.getItem(TASK_KEY);
    if (stored) {
      try {
        setTask(JSON.parse(stored) as Task);
      } catch {
        sessionStorage.removeItem(TASK_KEY);
      }
    }
  }, [initialTask]);

  useEffect(() => {
    if (task) sessionStorage.setItem(TASK_KEY, JSON.stringify(task));
    else sessionStorage.removeItem(TASK_KEY);
  }, [task]);

  // Fill in the document number of a task given only by id (link from a document page).
  useEffect(() => {
    if (!task?.id || task.number) return;
    const path = { pick: "issues", dispatch_pick: "dispatches", qc: "inspections", transfer_add: "transfers", transfer_confirm: "transfers" }[task.action];
    api<{ number: string }>(`workflow/v1/${path}/${task.id}`)
      .then((doc) => setTask((current) => (current && current.id === task.id ? { ...current, number: doc.number } : current)))
      .catch(() => undefined);
  }, [task]);

  useEffect(() => {
    setOnline(navigator.onLine);
    const up = () => {
      setOnline(true);
      void flush();
    };
    const down = () => setOnline(false);
    window.addEventListener("online", up);
    window.addEventListener("offline", down);
    void flush();
    const timer = window.setInterval(() => void flush(), REPLAY_MS);
    return () => {
      window.removeEventListener("online", up);
      window.removeEventListener("offline", down);
      window.clearInterval(timer);
    };
  }, [flush]);

  const describe = useCallback(
    (result: ScanResult): string => {
      const d = result.detail;
      switch (result.action) {
        case "qc":
          return t("done.qc", { number: result.number, lines: (d.line_nos as number[] | undefined)?.length ?? 0, left: Number(d.undecided ?? 0) });
        case "pick":
        case "dispatch_pick":
          return t("done.pick", { number: result.number, left: qty((d.left_to_pick as string | undefined) ?? "0") });
        case "transfer_add":
          return t("done.transferAdd", { number: result.number, quantity: qty(d.quantity as string | undefined) });
        case "transfer_confirm":
          return t("done.transferConfirm", { number: result.number, confirmed: Number(d.confirmed ?? 0), left: Number(d.unconfirmed ?? 0) });
      }
    },
    [t, qty],
  );

  /** Sends a scan action now, or queues it when offline (not transfer_add: that needs a lookup first). */
  const act = useCallback(
    async (action: ScanAction, body: Record<string, unknown>, code: string) => {
      const key = newKey("scan");
      const full = { ...body, code, scanned_at: new Date().toISOString() };
      const enqueue = async () => {
        try {
          await queue.add({ key, action, body: full, owner, queued_at: full.scanned_at, error: null });
          log(code, "queued", t("queued"));
        } catch (error) {
          log(code, "error", error instanceof Error && error.message === "QUEUE_FULL" ? t("queueFull") : t("queueUnavailable"));
        }
        await refreshQueue();
      };
      if (!navigator.onLine && action !== "transfer_add") return enqueue();
      try {
        log(code, "ok", describe(await queue.send(action, full, key)));
        return true;
      } catch (error) {
        if (queue.isTransient(error) && action !== "transfer_add") return enqueue();
        log(code, "error", message(error));
        return false;
      }
    },
    [owner, log, t, refreshQueue, describe, message],
  );

  const taskBody = useCallback(
    (current: Task): Record<string, unknown> => {
      switch (current.action) {
        case "qc":
          return {
            decision: qc.decision,
            ...(qc.decision === "fail" ? { reason_code: qc.reason } : {}),
            ...(current.id ? { inspection_id: current.id } : {}),
          };
        case "pick":
          return { issue_id: current.id, ...(isQuantity(pickQty) ? { quantity: pickQty.trim() } : {}) };
        case "dispatch_pick":
          return { dispatch_id: current.id, ...(isQuantity(pickQty) ? { quantity: pickQty.trim() } : {}) };
        case "transfer_confirm":
          return { transfer_id: current.id };
        case "transfer_add":
          return { transfer_id: current.id };
      }
    },
    [qc, pickQty],
  );

  const handle = useCallback(
    async (raw: string) => {
      const text = raw.trim();
      if (!text) return;
      setValue("");
      const parsed = parseValue(text);
      if (!parsed) {
        log(text, "error", message(new ApiError(422, "INVALID_CODE")));
        return;
      }
      setBusy(true);
      try {
        if (task && task.action !== "transfer_add") {
          if (task.action === "qc" && qc.decision === "fail" && !qc.reason) {
            log(parsed.code, "error", t("reasonFirst"));
            return;
          }
          await act(task.action, taskBody(task), parsed.code);
          return;
        }
        let found: Resolved;
        try {
          found = await api<Resolved>("qr/v1/resolve", { query: { value: text } });
        } catch (error) {
          setResolved(null);
          log(parsed.code, "error", queue.isTransient(error) ? t("offlineLookup") : message(error));
          return;
        }
        if (task?.action === "transfer_add") {
          const add = found.actions.find((a) => a.action === "transfer_add");
          if (!add) {
            log(found.code, "error", t("notAddable"));
            return;
          }
          await act(
            "transfer_add",
            { transfer_id: task.id, stock_item_id: add.stock_item_id, sku_id: add.sku_id, quantity: add.quantity, qc_status: add.qc_status ?? "passed" },
            found.code,
          );
          return;
        }
        setResolved(found);
        feedback(true);
      } finally {
        setBusy(false);
        inputRef.current?.focus();
      }
    },
    [task, qc, act, taskBody, log, message, t],
  );

  const camera = useCamera(videoRef, (scanned) => void handle(scanned));

  useEffect(() => {
    if (initialCode) void handle(initialCode);
    // only the code given in the URL, once
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function runAction(a: ResolvedAction, r: Resolved, decision?: "pass" | "fail", reason?: string) {
    setBusy(true);
    try {
      if (a.action === "qc") await act("qc", { decision, ...(decision === "fail" ? { reason_code: reason } : {}) }, r.code);
      else if (a.action === "pick") await act("pick", { issue_id: a.document_id }, r.code);
      else if (a.action === "transfer_confirm") await act("transfer_confirm", { transfer_id: a.document_id }, r.code);
    } finally {
      setBusy(false);
      inputRef.current?.focus();
    }
  }

  const refused = queued.filter((q) => q.error !== null);

  return (
    <div className="scan">
      {!online ? (
        <p className="banner banner-warning" role="status">
          {task && task.action !== "transfer_add" ? t("offlineTask") : t("offlineNoTask")}
        </p>
      ) : null}

      <ModeBar task={task} onChange={setTask} canQc={canQc} canOperate={canOperate} />

      {task?.action === "qc" ? (
        <div className="toolbar toolbar-wrap" role="group" aria-label={t("qcOptions")}>
          <div className="segmented" role="radiogroup" aria-label={t("decision")}>
            {(["pass", "fail"] as const).map((d) => (
              <button
                key={d}
                type="button"
                role="radio"
                aria-checked={qc.decision === d}
                className={`button button-small ${qc.decision === d ? (d === "fail" ? "button-danger" : "button-primary") : "button-secondary"}`}
                onClick={() => setQc((v) => ({ ...v, decision: d }))}
              >
                {t(d)}
              </button>
            ))}
          </div>
          {qc.decision === "fail" ? (
            <label className="field-inline">
              <span className="visually-hidden">{t("reason")}</span>
              <select className="select" aria-label={t("reason")} value={qc.reason} onChange={(e) => setQc((v) => ({ ...v, reason: e.target.value }))}>
                <option value="">{t("reason")}</option>
                {QC_REASONS.filter((r) => r !== "other").map((r) => (
                  <option key={r} value={r}>
                    {t(`reasons.${r}`)}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
        </div>
      ) : null}
      {task?.action === "pick" || task?.action === "dispatch_pick" ? (
        <div className="toolbar">
          <label className="field-inline">
            <span>{t("pickQuantity")}</span>
            <input
              className="input"
              inputMode="decimal"
              placeholder={t("pickAll")}
              value={pickQty}
              aria-invalid={(pickQty !== "" && !isQuantity(pickQty)) || undefined}
              onChange={(e) => setPickQty(e.target.value)}
            />
          </label>
        </div>
      ) : null}

      <form
        className="scan-input"
        onSubmit={(e) => {
          e.preventDefault();
          void handle(value);
        }}
      >
        <label htmlFor={inputId} className="field-label">
          {t("inputLabel")}
        </label>
        <div className="scan-row">
          <input
            id={inputId}
            ref={inputRef}
            className="input input-code scan-field"
            autoFocus
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            enterKeyHint="go"
            maxLength={512}
            value={value}
            aria-describedby={`${inputId}-hint`}
            onChange={(e) => setValue(e.target.value)}
          />
          <button type="submit" className="button button-primary" disabled={busy || !value.trim()} aria-busy={busy || undefined}>
            {t("go")}
          </button>
          <button
            type="button"
            className="button button-secondary"
            aria-pressed={camera.state === "on"}
            onClick={() => (camera.state === "on" || camera.state === "starting" ? camera.stop() : void camera.start())}
          >
            {camera.state === "on" ? t("cameraOff") : t("cameraOn")}
          </button>
        </div>
        <p id={`${inputId}-hint`} className="field-hint">
          {t("inputHint")}
        </p>
      </form>

      {camera.state === "denied" ? <p className="banner banner-warning">{t("cameraDenied")}</p> : null}
      {camera.state === "unavailable" ? <p className="banner banner-warning">{t("cameraUnavailable")}</p> : null}
      <video ref={videoRef} className="scan-video" hidden={camera.state !== "on" && camera.state !== "starting"} muted playsInline aria-label={t("cameraView")} />

      {resolved && !task ? <ResolvedCard r={resolved} busy={busy} canQc={canQc} onAction={runAction} /> : null}

      {queued.length > 0 ? (
        <section className="settings-section" aria-labelledby="queue-title">
          <h2 id="queue-title" className="section-title">
            {t("queueTitle", { count: queued.length })}
          </h2>
          <p className="field-hint">{t("queueHint")}</p>
          <div className="row-actions">
            <button type="button" className="button button-secondary" disabled={!online} onClick={() => void flush()}>
              {t("sendNow")}
            </button>
          </div>
          {refused.length > 0 ? (
            <ul className="queue-list">
              {refused.map((q) => (
                <li key={q.key} className="queue-refused">
                  <span className="code">{String(q.body.code)}</span> <span>{message(new ApiError(409, q.error ?? "INTERNAL_ERROR"))}</span>
                  <button
                    type="button"
                    className="button button-secondary button-small"
                    onClick={() => void queue.remove(q.key).then(refreshQueue)}
                  >
                    {t("dismiss")}
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
        </section>
      ) : null}

      <section aria-labelledby="history-title">
        <h2 id="history-title" className="section-title">
          {t("history")}
        </h2>
        {history.length === 0 ? (
          <p className="field-hint">{t("historyEmpty")}</p>
        ) : (
          <ol className="scan-history" aria-live="polite">
            {history.map((h) => (
              <li key={h.id} className={`scan-entry scan-${h.outcome}`}>
                <span className="badge">{t(`outcome.${h.outcome}`)}</span>
                {h.code ? <span className="code">{h.code}</span> : null}
                <span>{h.text}</span>
              </li>
            ))}
          </ol>
        )}
      </section>
      <HowTo />
    </div>
  );
}

/**
 * Look up (the default) needs nothing chosen: any scan shows what the code is and offers what can be done.
 * A batch task is optional, for scanning many items into one job without a click per item (and offline).
 */
function ModeBar({ task, onChange, canQc, canOperate }: { task: Task | null; onChange: (t: Task | null) => void; canQc: boolean; canOperate: boolean }) {
  const t = useTranslations("scan");
  const [choosing, setChoosing] = useState(false);
  const batch = task !== null || choosing;
  const canTask = canQc || canOperate;
  return (
    <div className="scan-mode">
      {canTask ? (
        <div className="segmented" role="radiogroup" aria-label={t("mode")}>
          <button
            type="button"
            role="radio"
            aria-checked={!batch}
            className={`button button-small ${batch ? "button-secondary" : "button-primary"}`}
            onClick={() => {
              setChoosing(false);
              onChange(null);
            }}
          >
            <Icon name="scan" size={18} /> {t("modeLookup")}
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={batch}
            className={`button button-small ${batch ? "button-primary" : "button-secondary"}`}
            onClick={() => setChoosing(true)}
          >
            <Icon name="check" size={18} /> {t("modeTask")}
          </button>
        </div>
      ) : null}
      <p className="field-hint">{batch ? t("modeTaskHint") : t("modeLookupHint")}</p>
      {task ? (
        <div className="banner banner-info scan-task" role="status">
          <span>
            <strong>{t(`tasks.${task.action}`)}</strong>
            {task.id ? (
              <>
                {" · "}
                <span className="code">{task.number ?? "…"}</span>
              </>
            ) : (
              ` · ${t("anyInspection")}`
            )}
          </span>
          <button type="button" className="button button-secondary button-small" onClick={() => onChange(null)}>
            {t("endTask")}
          </button>
        </div>
      ) : choosing ? (
        <TaskPicker
          canQc={canQc}
          canOperate={canOperate}
          onPick={(next) => {
            setChoosing(false);
            onChange(next);
          }}
          onCancel={() => setChoosing(false)}
        />
      ) : null}
    </div>
  );
}

function HowTo() {
  const t = useTranslations("scan");
  return (
    <details className="scan-how">
      <summary>{t("howTitle")}</summary>
      <ol>
        <li>{t("how1")}</li>
        <li>{t("how2")}</li>
        <li>{t("how3")}</li>
        <li>{t("how4")}</li>
      </ol>
    </details>
  );
}

const TASK_SOURCES: Record<ScanAction, { path: string; statuses: string[] }> = {
  pick: { path: "workflow/v1/issues", statuses: ["approved", "partially_fulfilled"] },
  dispatch_pick: { path: "workflow/v1/dispatches", statuses: ["ready"] },
  transfer_confirm: { path: "workflow/v1/transfers", statuses: ["in_transit"] },
  transfer_add: { path: "workflow/v1/transfers", statuses: ["draft"] },
  qc: { path: "workflow/v1/inspections", statuses: ["open"] },
};

function TaskPicker({ canQc, canOperate, onPick, onCancel }: { canQc: boolean; canOperate: boolean; onPick: (t: Task) => void; onCancel: () => void }) {
  const t = useTranslations("scan");
  const message = useOpsError();
  const ids = { action: useId(), doc: useId() };
  const actions = ([...(canOperate ? ["pick", "dispatch_pick", "transfer_confirm", "transfer_add"] : []), ...(canQc ? ["qc"] : [])] as ScanAction[]);
  const [action, setAction] = useState<ScanAction>(actions[0] ?? "qc");
  const [docs, setDocs] = useState<{ id: string; number: string }[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [doc, setDoc] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const source = TASK_SOURCES[action];
    setDocs(null);
    setDoc("");
    setError(null);
    Promise.all(
      source.statuses.map((status) => api<Paged<{ id: string; number: string }>>(source.path, { query: { status, limit: 100 }, signal: controller.signal })),
    )
      .then((pages) => setDocs(pages.flatMap((p) => p.items)))
      .catch((failure: unknown) => {
        if (!(failure instanceof DOMException)) setError(failure);
      });
    return () => controller.abort();
  }, [action]);

  return (
    <form
      className="settings-section scan-picker"
      onSubmit={(e) => {
        e.preventDefault();
        const chosen = docs?.find((d) => d.id === doc);
        onPick({ action, id: chosen?.id ?? null, number: chosen?.number ?? null });
      }}
    >
      <div className="form-grid">
        <div className="field">
          <label htmlFor={ids.action} className="field-label">
            {t("taskType")}
          </label>
          <select id={ids.action} className="select" value={action} onChange={(e) => setAction(e.target.value as ScanAction)}>
            {actions.map((a) => (
              <option key={a} value={a}>
                {t(`tasks.${a}`)}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={ids.doc} className="field-label">
            {t("document")}
          </label>
          <select id={ids.doc} className="select" value={doc} required={action !== "qc"} disabled={docs === null} onChange={(e) => setDoc(e.target.value)}>
            <option value="">{action === "qc" ? t("anyInspection") : docs?.length === 0 ? t("noDocuments") : "—"}</option>
            {(docs ?? []).map((d) => (
              <option key={d.id} value={d.id}>
                {d.number}
              </option>
            ))}
          </select>
          {error ? <p className="field-hint">{message(error)}</p> : null}
        </div>
      </div>
      <p className="field-hint">{t(`taskHelp.${action}`)}</p>
      <p className="field-hint">{t("taskHint")}</p>
      <div className="form-actions">
        <button type="button" className="button button-secondary" onClick={onCancel}>
          {t("cancel")}
        </button>
        <button type="submit" className="button button-primary">
          {t("start")}
        </button>
      </div>
    </form>
  );
}

function uniqueBy<T>(items: T[], key: (item: T) => string): T[] {
  const seen = new Set<string>();
  return items.filter((item) => {
    const k = key(item);
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="fact">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function ResolvedCard({
  r,
  busy,
  canQc,
  onAction,
}: {
  r: Resolved;
  busy: boolean;
  canQc: boolean;
  onAction: (a: ResolvedAction, r: Resolved, decision?: "pass" | "fail", reason?: string) => Promise<void>;
}) {
  const t = useTranslations("scan");
  const qty = useQty();
  const [reason, setReason] = useState("");
  const qcAction = r.actions.find((a) => a.action === "qc");
  const isStock = r.target === "item";
  const { data: origin } = useLoad<Paged<StockRow>>(isStock ? "inventory/v1/stock" : null, { q: r.code, limit: 20 });
  const mine = (origin?.items ?? []).filter((s) => s.code === r.code || s.pack_code === r.code);
  const sources = uniqueBy(mine, (s) => `${s.source_id}-${s.qc_document_id}`).filter((s) => s.source_id || s.qc_document_id);
  return (
    <section className="settings-section resolved" aria-labelledby="resolved-title">
      <div className="resolved-head">
        <h2 id="resolved-title" className="section-title">
          <span className="code">{r.code}</span> <span className="badge badge-muted">{t(`kinds.${r.kind}` as never)}</span>
        </h2>
        <span className="row-actions">
          {isStock && r.kind !== "pack" ? <TraceButton id={r.id} code={r.code} /> : null}
          {r.sku ? (
            <Link href={stockHref({ sku: { id: r.sku.id, label: r.sku.code } })} className="button button-secondary button-small">
              {t("allStockOf", { code: r.sku.code })}
            </Link>
          ) : null}
        </span>
      </div>
      <dl className="facts">
        {r.sku ? <Fact label={t("product")}>{`${r.sku.code} · ${r.sku.name}`}</Fact> : r.name ? <Fact label={t("name")}>{r.name}</Fact> : null}
        {r.pack_code ? <Fact label={t("packLabel")}>{r.pack_code}</Fact> : null}
        {r.unit_index ? <Fact label={t("unitLabel")}>{r.unit_index}</Fact> : null}
        {r.expiry_date ? <Fact label={t("expiryLabel")}>{r.expiry_date}</Fact> : null}
        {sources.length > 0 ? (
          <Fact label={t("cameFrom")}>
            <span className="cell-stack">
              {sources.map((s) => (
                <span key={`${s.source_id}-${s.qc_document_id}`} className="cell-stack">
                  {s.source_id ? <DocLink type={s.source_type} id={s.source_id} number={s.source_number} /> : null}
                  {s.qc_document_id ? <DocLink type="quality_inspection" id={s.qc_document_id} number={s.qc_number} /> : null}
                </span>
              ))}
            </span>
          </Fact>
        ) : null}
      </dl>

      <div className="row-actions resolved-actions">
        {qcAction && canQc ? (
          <>
            <button type="button" className="button button-primary" disabled={busy} onClick={() => void onAction(qcAction, r, "pass")}>
              {t("qcPass")}
            </button>
            <label className="field-inline">
              <span className="visually-hidden">{t("reason")}</span>
              <select className="select" aria-label={t("reason")} value={reason} onChange={(e) => setReason(e.target.value)}>
                <option value="">{t("reason")}</option>
                {QC_REASONS.filter((x) => x !== "other").map((x) => (
                  <option key={x} value={x}>
                    {t(`reasons.${x}`)}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" className="button button-danger" disabled={busy || !reason} onClick={() => void onAction(qcAction, r, "fail", reason)}>
              {t("qcFail")}
            </button>
          </>
        ) : null}
        {r.actions
          .filter((a) => a.action === "pick" || a.action === "transfer_confirm")
          .map((a) => (
            <button key={`${a.action}-${a.document_id}`} type="button" className="button button-primary" disabled={busy} onClick={() => void onAction(a, r)}>
              {t(a.action === "pick" ? "pickFor" : "confirmFor", { number: a.number ?? "…" })}
            </button>
          ))}
        {r.actions.some((a) => a.action === "print_label") ? (
          <Link href={`/app/print?codes=${encodeURIComponent(r.code)}`} className="button button-secondary">
            {t("printLabel")}
          </Link>
        ) : null}
      </div>

      {r.positions.length > 0 ? (
        <table className="data-table">
          <caption className="section-title">{t("where")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("place")}</th>
              <th scope="col">{t("qcStatus")}</th>
              <th scope="col">{t("quantity")}</th>
              <th scope="col">{t("reserved")}</th>
            </tr>
          </thead>
          <tbody>
            {r.positions.map((p) => (
              <tr key={`${p.facility_id}-${p.store_id}-${p.qc_status}`}>
                <td data-label={t("place")} className="code">
                  {p.facility_code} / {p.store_code}
                </td>
                <td data-label={t("qcStatus")}>
                  <StatusIcon status={p.qc_status} label={t(`qc.${p.qc_status}` as never)} />
                </td>
                <td data-label={t("quantity")}>
                  {qty(p.quantity)} {r.sku?.uom ?? ""}
                </td>
                <td data-label={t("reserved")}>{qty(p.reserved)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}

      {r.documents.length > 0 ? (
        <>
          <h3 className="section-title">{t("documents")}</h3>
          <ul className="queue-list">
            {r.documents.map((d) => (
              <li key={`${d.relation}-${d.document_id}`}>
                <Link href={`/app/${d.document_type === "stock_issue" ? "consumption" : "transfers"}/${d.document_id}`} className="link code">
                  {d.number ?? "…"}
                </Link>
                <span className="cell-meta">
                  {t(`relation.${d.relation}` as never)} · {qty(d.quantity)}
                </span>
              </li>
            ))}
          </ul>
        </>
      ) : null}

      {r.contents.length > 0 ? (
        <details>
          <summary>{t("contents", { count: r.contents.length })}</summary>
          <ul className="code-list">
            {r.contents.map((c) => (
              <li key={c.code}>
                <span className="code">{c.code}</span> <span className="cell-meta">{qty(c.quantity)}</span>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}
