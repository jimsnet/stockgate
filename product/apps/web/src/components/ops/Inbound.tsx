"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useCallback, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { editableQty, useAction, useDates, useDocument, usePlaces, useQty } from "./data";
import { DocFrame } from "./DocFrame";
import { DocList } from "./DocList";
import { LineEditor, newLine, type LineBase } from "./LineEditor";
import type { Receipt } from "./types";
import { ConfirmButton, DocStatus, ErrorBanner, Facts, facilityOption, Loading, Picker, StoreSelect, TextField, type Option } from "./ui";

const BASE = "workflow/v1/receipts";

export function ReceiptsList({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("ops.inbound");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  return (
    <DocList<Receipt>
      resource={BASE}
      label={t("list")}
      statuses={["draft", "posting", "posted", "cancelled"]}
      searchLabel={t("search")}
      empty={{ title: t("emptyTitle"), body: t("emptyBody") }}
      create={canWrite ? { href: "/app/inbound/new", label: t("new") } : undefined}
      href={(r) => `/app/inbound/${r.id}`}
      number={(r) => r.number}
      columns={[
        { key: "number", label: tc("number"), render: (r) => r.number },
        { key: "status", label: tc("status"), render: (r) => <DocStatus status={r.status} /> },
        { key: "facility", label: tc("facility"), render: (r) => <span className="code">{r.facility_code}</span> },
        { key: "ref", label: t("sourceRef"), render: (r) => r.source_ref ?? "—" },
        { key: "lines", label: tc("lines"), render: (r) => r.line_count },
        { key: "created", label: tc("created"), render: (r) => dates.dateTime(r.created_at) },
      ]}
    />
  );
}
interface Line extends LineBase {
  lot_code: string;
  expiry_date: string;
  block_size: string;
}

const blankLine = () => newLine<Line>({ lot_code: "", expiry_date: "", block_size: "" });

interface Draft {
  facility: Option | null;
  store_id: string;
  source_ref: string;
  notes: string;
  lines: Line[];
}

function toDraft(r: Receipt): Draft {
  return {
    facility: { id: r.facility_id, label: r.facility_code },
    store_id: r.store_id ?? "",
    source_ref: r.source_ref ?? "",
    notes: r.notes ?? "",
    lines: (r.lines ?? []).map((l) => ({
      key: `${l.line_no}`,
      sku: { id: l.sku_id, label: l.sku_code },
      info: null,
      quantity: editableQty(l.quantity),
      lot_code: l.lot_code ?? "",
      expiry_date: l.expiry_date ?? "",
      block_size: l.block_size ? String(l.block_size) : "",
    })),
  };
}

function toBody(d: Draft) {
  return {
    facility_id: d.facility?.id,
    store_id: d.store_id || null,
    source_ref: d.source_ref.trim() || null,
    notes: d.notes.trim() || null,
    lines: d.lines.map((l) => {
      const mode = l.info?.tracking_mode;
      return {
        sku_id: l.sku?.id,
        quantity: l.quantity.trim(),
        lot_code: mode === "lot_quantity" && l.lot_code.trim() ? l.lot_code.trim() : null,
        expiry_date: l.expiry_date || null,
        block_size: mode && mode !== "lot_quantity" && l.block_size ? Number(l.block_size) : null,
      };
    }),
  };
}

export function ReceiptView({ id, canWrite }: { id: string; canWrite: boolean }) {
  const t = useTranslations("ops.inbound");
  const isNew = id === "new";
  const { data, setData, error, reload, waiting } = useDocument<Receipt>(isNew ? null : `${BASE}/${id}`);
  if (isNew) return <ReceiptEditor receipt={null} canWrite={canWrite} onSaved={() => undefined} />;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  if (data.status === "draft" && canWrite) return <ReceiptEditor receipt={data} canWrite={canWrite} onSaved={setData} />;
  return <ReceiptDetail receipt={data} waiting={waiting} back={t("back")} />;
}

function ReceiptEditor({ receipt, canWrite, onSaved }: { receipt: Receipt | null; canWrite: boolean; onSaved: (r: Receipt) => void }) {
  const t = useTranslations("ops.inbound");
  const td = useTranslations("ops.doc");
  const router = useRouter();
  const places = usePlaces();
  const initial = useMemo<Draft>(
    () => (receipt ? toDraft(receipt) : { facility: null, store_id: "", source_ref: "", notes: "", lines: [blankLine()] }),
    [receipt],
  );
  const [draft, setDraft] = useState<Draft>(initial);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const done = useCallback((r: Receipt) => onSaved(r), [onSaved]);
  const action = useAction<Receipt>(done);
  const dirty = JSON.stringify(toBody(draft)) !== JSON.stringify(toBody(initial)) || receipt === null;

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      if (receipt === null) {
        const created = await api<Receipt>(BASE, { method: "POST", body: toBody(draft) });
        router.replace(`/app/inbound/${created.id}`);
      } else {
        const saved = await api<Receipt>(`${BASE}/${receipt.id}`, { method: "PUT", body: toBody(draft), version: receipt.version });
        onSaved(saved);
        setDraft(toDraft(saved));
      }
    } catch (failure) {
      setSaveError(failure);
    } finally {
      setSaving(false);
    }
  }

  const actions =
    receipt && canWrite ? (
      <>
        <ConfirmButton
          label={t("post")}
          title={t("postTitle", { number: receipt.number })}
          body={t("postBody")}
          disabled={dirty || receipt.line_count === 0}
          busy={action.busy === "post"}
          onConfirm={() => action.run("post", `${BASE}/${receipt.id}/post`, undefined, receipt.version)}
        />
        <ConfirmButton
          label={td("cancel")}
          title={td("cancelTitle", { number: receipt.number })}
          body={td("cancelBody")}
          danger
          busy={action.busy === "cancel"}
          onConfirm={() => action.run("cancel", `${BASE}/${receipt.id}/cancel`, undefined, receipt.version)}
        />
      </>
    ) : null;

  return (
    <DocFrame
      back={{ href: "/app/inbound", label: t("back") }}
      title={receipt?.number ?? t("new")}
      status={receipt?.status}
      lastError={receipt?.last_error}
      actionError={action.error}
      actions={actions}
    >
      {dirty && receipt ? <p className="field-hint">{td("saveFirst")}</p> : null}
      <form className="doc-form" onSubmit={(e) => void save(e)}>
        <ErrorBanner error={saveError} />
        <div className="form-grid">
          <Picker
            label={t("facility")}
            value={draft.facility}
            required
            resource="catalog/v1/facilities"
            toOption={facilityOption}
            onChange={(facility) => setDraft((d) => ({ ...d, facility }))}
          />
          <StoreSelect
            label={t("store")}
            value={draft.store_id}
            stores={places.stores}
            emptyLabel={places.defaultStore ? t("defaultStore", { code: places.defaultStore.code }) : t("defaultStoreAny")}
            onChange={(store_id) => setDraft((d) => ({ ...d, store_id }))}
          />
          <TextField label={t("sourceRef")} hint={t("sourceRefHint")} value={draft.source_ref} max={200} onChange={(source_ref) => setDraft((d) => ({ ...d, source_ref }))} />
          <TextField label={t("notes")} value={draft.notes} max={2000} onChange={(notes) => setDraft((d) => ({ ...d, notes }))} />
        </div>
        <LineEditor<Line>
          lines={draft.lines}
          blank={blankLine}
          onChange={(apply) => setDraft((d) => ({ ...d, lines: apply(d.lines) }))}
          extra={(line, set) => {
            const mode = line.info?.tracking_mode;
            return (
              <>
                {mode === "lot_quantity" ? (
                  <TextField label={t("lot")} value={line.lot_code} max={64} code onChange={(lot_code) => set({ lot_code })} />
                ) : null}
                <div className="field">
                  <label htmlFor={`${line.key}-exp`} className="field-label">
                    {t("expiry")}
                  </label>
                  <input
                    id={`${line.key}-exp`}
                    type="date"
                    className="input"
                    value={line.expiry_date}
                    onChange={(e) => set({ expiry_date: e.target.value })}
                  />
                </div>
                {mode && mode !== "lot_quantity" ? (
                  <div className="field">
                    <label htmlFor={`${line.key}-blk`} className="field-label">
                      {t("blockSize")}
                    </label>
                    <input
                      id={`${line.key}-blk`}
                      className="input"
                      type="number"
                      min={1}
                      max={10000}
                      placeholder={line.info?.default_block_size ? String(line.info.default_block_size) : ""}
                      value={line.block_size}
                      onChange={(e) => set({ block_size: e.target.value })}
                    />
                  </div>
                ) : null}
              </>
            );
          }}
        />
        <div className="form-actions">
          <button type="submit" className="button button-primary" disabled={saving || !dirty} aria-busy={saving || undefined}>
            {saving ? td("saving") : td("saveDraft")}
          </button>
        </div>
      </form>
    </DocFrame>
  );
}

function ReceiptDetail({ receipt, waiting, back }: { receipt: Receipt; waiting: boolean; back: string }) {
  const t = useTranslations("ops.inbound");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  const dates = useDates();
  const places = usePlaces();
  const codes = [...(receipt.result?.packs ?? []).map((p) => p.code), ...(receipt.result?.stock_items ?? []).filter((i) => !i.pack_id).map((i) => i.code)];
  return (
    <DocFrame back={{ href: "/app/inbound", label: back }} title={receipt.number} status={receipt.status} waiting={waiting} lastError={receipt.last_error}>
      <Facts
        items={[
          [t("facility"), <span key="f" className="code">{receipt.facility_code}</span>],
          [
            t("store"),
            receipt.store_id ? (
              <span key="s" className="code">{places.storeCode(receipt.store_id)}</span>
            ) : places.defaultStore ? (
              t("defaultStore", { code: places.defaultStore.code })
            ) : (
              t("defaultStoreAny")
            ),
          ],
          [t("sourceRef"), receipt.source_ref ?? "—"],
          [tc("created"), dates.dateTime(receipt.created_at)],
          [t("postedAt"), dates.dateTime(receipt.posted_at)],
          [t("notes"), receipt.notes ?? "—"],
        ]}
      />
      <LinesTable receipt={receipt} qty={qty} date={dates.date} />
      {receipt.status === "posted" ? (
        <section className="settings-section" aria-labelledby="received-title">
          <h3 id="received-title" className="section-title">
            {t("received")}
          </h3>
          <p className="field-hint">{t("receivedHint", { count: codes.length })}</p>
          <div className="row-actions">
            {codes.length > 0 ? (
              <Link href={`/app/print?codes=${encodeURIComponent(codes.slice(0, 500).join(","))}`} className="button button-primary">
                {t("printLabels")}
              </Link>
            ) : null}
            {receipt.inspection_id ? (
              <Link href={`/app/qc/${receipt.inspection_id}`} className="button button-secondary">
                {t("openInspection")}
              </Link>
            ) : null}
          </div>
          <ul className="code-list">
            {codes.slice(0, 200).map((c) => (
              <li key={c} className="code">
                {c}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </DocFrame>
  );
}

function LinesTable({ receipt, qty, date }: { receipt: Receipt; qty: (v: string) => string; date: (v: string | null) => string }) {
  const t = useTranslations("ops.inbound");
  const tc = useTranslations("ops.cols");
  return (
    <table className="data-table">
      <caption className="visually-hidden">{tc("lines")}</caption>
      <thead>
        <tr>
          <th scope="col">#</th>
          <th scope="col">{tc("sku")}</th>
          <th scope="col">{tc("quantity")}</th>
          <th scope="col">{t("lot")}</th>
          <th scope="col">{t("expiry")}</th>
        </tr>
      </thead>
      <tbody>
        {(receipt.lines ?? []).map((l) => (
          <tr key={l.line_no}>
            <td data-label="#">{l.line_no}</td>
            <td data-label={tc("sku")} className="code">
              {l.sku_code}
            </td>
            <td data-label={tc("quantity")}>{qty(l.quantity)}</td>
            <td data-label={t("lot")}>{l.lot_code ?? "—"}</td>
            <td data-label={t("expiry")}>{date(l.expiry_date)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
