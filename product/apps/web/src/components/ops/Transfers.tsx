"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useId, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { IconButton } from "../IconButton";
import { editableQty, useAction, useDates, useDocument, useLoad, usePlaces, useQty } from "./data";
import { DocFrame } from "./DocFrame";
import { DocList } from "./DocList";
import { SkuLink, StockCodeLink } from "./StockLinks";
import { LineEditor, newLine, type LineBase } from "./LineEditor";
import { TransferScan } from "./TransferScan";
import type { Route, Transfer, WorkflowSettings } from "./types";
import { ActedBy, ConfirmButton, ErrorBanner, Facts, facilityOption, Loading, Person, Picker, StatusCell, StoreSelect, TextField, type Option } from "./ui";

const BASE = "workflow/v1/transfers";
const KINDS: Transfer["kind"][] = ["relocation", "custody", "relocation_custody"];

export function TransfersList({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("ops.transfers");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  const places = usePlaces();
  return (
    <DocList<Transfer>
      resource={BASE}
      label={t("list")}
      statuses={["draft", "approved", "shipping", "in_transit", "receiving", "received", "cancelled"]}
      searchLabel={t("search")}
      empty={{ title: t("emptyTitle"), body: t("emptyBody") }}
      create={canWrite ? { href: "/app/transfers/new", label: t("new") } : undefined}
      href={(r) => `/app/transfers/${r.id}`}
      number={(r) => r.number}
      columns={[
        { key: "number", label: tc("number"), render: (r) => r.number },
        { key: "status", label: tc("status"), render: (r) => <StatusCell status={r.status} /> },
        {
          key: "kind",
          label: t("kind"),
          render: (r) => t(`kinds.${r.kind}`),
          filter: { kind: "select", options: KINDS.map((k) => ({ value: k, label: t(`kinds.${k}`) })) },
        },
        {
          key: "from",
          label: t("from"),
          render: (r) => (
            <span className="code">
              {places.facilityCode(r.from_facility_id)} / {places.storeCode(r.from_store_id)}
            </span>
          ),
        },
        {
          key: "to",
          label: t("to"),
          render: (r) => (
            <span className="code">
              {places.facilityCode(r.to_facility_id)} / {places.storeCode(r.to_store_id)}
            </span>
          ),
        },
        { key: "route", label: t("route"), render: (r) => <span className="code">{r.route_code}</span> },
        { key: "created", label: tc("created"), render: (r) => dates.dateTime(r.created_at), filter: { kind: "date" } },
      ]}
    />
  );
}

interface Line extends LineBase {
  qc_status: "pending" | "passed" | "failed";
  stock_item_id: string | null;
  code: string | null;
}

const blankLine = () => newLine<Line>({ qc_status: "passed", stock_item_id: null, code: null });
const isBlank = (l: Line) => !l.sku && !l.quantity.trim();

interface Draft {
  from: Option | null;
  from_store_id: string;
  to: Option | null;
  to_store_id: string;
  reason: string;
  lines: Line[];
}

const toDraft = (r: Transfer, code: (id: string) => string): Draft => ({
  from: { id: r.from_facility_id, label: code(r.from_facility_id) },
  from_store_id: r.from_store_id,
  to: { id: r.to_facility_id, label: code(r.to_facility_id) },
  to_store_id: r.to_store_id,
  reason: r.reason ?? "",
  lines: (r.lines ?? []).map((l) => ({
    key: `${l.line_no}`,
    sku: { id: l.sku_id, label: l.sku_code },
    info: null,
    quantity: editableQty(l.quantity),
    qc_status: l.qc_status,
    stock_item_id: l.stock_item_id,
    code: l.code,
  })),
});

const toBody = (d: Draft) => ({
  from_facility_id: d.from?.id,
  from_store_id: d.from_store_id,
  to_facility_id: d.to?.id,
  to_store_id: d.to_store_id,
  reason: d.reason.trim() || null,
  lines: d.lines.map((l) => ({
    sku_id: l.sku?.id,
    quantity: l.quantity.trim(),
    qc_status: l.qc_status,
    ...(l.stock_item_id ? { stock_item_id: l.stock_item_id, code: l.code } : {}),
  })),
});

interface ViewProps {
  id: string;
  userId: string;
  roles: string[];
  canWrite: boolean;
  canApprove: boolean;
}

export function TransferView({ id, userId, roles, canWrite, canApprove }: ViewProps) {
  const isNew = id === "new";
  const { data, setData, error, reload, waiting } = useDocument<Transfer>(isNew ? null : `${BASE}/${id}`);
  const { data: settings } = useLoad<WorkflowSettings>("workflow/v1/settings");
  const t = useTranslations("ops.transfers");
  if (isNew) return <TransferEditor transfer={null} onSaved={() => undefined} extra={null} />;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const editable = (data.status === "draft" || data.status === "approved") && canWrite;
  const actions = <TransferActions transfer={data} onChange={setData} userId={userId} roles={roles} canWrite={canWrite} canApprove={canApprove} settings={settings} />;
  const ownApproval =
    data.status === "draft" && data.requires_approval_role !== null && canApprove && data.created_by === userId && settings !== null && !settings.allow_self_approval;
  const notice = ownApproval ? (
    <p className="banner banner-warning" role="note">
      {t("ownTransfer")}
    </p>
  ) : null;
  if (data.status === "draft" && canWrite) return <TransferEditor transfer={data} onSaved={setData} extra={actions} notice={notice} />;
  return <TransferDetail transfer={data} waiting={waiting} actions={editable || canWrite || canApprove ? actions : null} notice={notice} />;
}

function useTransferAction(transfer: Transfer, onChange: (t: Transfer) => void) {
  const action = useAction<Transfer>(onChange);
  const path = `${BASE}/${transfer.id}`;
  return { ...action, go: (name: string, body?: unknown) => action.run(name, `${path}/${name}`, body, transfer.version) };
}

function TransferActions({
  transfer,
  onChange,
  userId,
  roles,
  canWrite,
  canApprove,
  settings,
}: {
  transfer: Transfer;
  onChange: (t: Transfer) => void;
  userId: string;
  roles: string[];
  canWrite: boolean;
  canApprove: boolean;
  settings: WorkflowSettings | null;
}) {
  const t = useTranslations("ops.transfers");
  const td = useTranslations("ops.doc");
  const action = useTransferAction(transfer, onChange);
  const s = transfer.status;
  const role = transfer.requires_approval_role;
  const roleOk = role === "tenant_admin" ? roles.some((r) => r === "tenant_admin" || r === "platform_admin") : canApprove;
  const own = transfer.created_by === userId && settings !== null && !settings.allow_self_approval;
  const confirmed = (transfer.transit ?? []).some((x) => x.status === "in_transit" && x.confirmed_at);
  return (
    <>
      {s === "draft" && role && roleOk ? (
        <ConfirmButton
          label={t("approve")}
          title={t("approveTitle", { number: transfer.number })}
          body={own ? t("ownTransfer") : t("approveBody")}
          disabled={own}
          busy={action.busy === "approve"}
          onConfirm={() => action.go("approve")}
        />
      ) : null}
      {(s === "draft" || s === "approved") && canWrite ? (
        <>
          {s === "draft" ? (
            <Link href={`/app/scan?task=transfer_add&id=${transfer.id}`} className="button button-secondary">
              {t("addByScan")}
            </Link>
          ) : null}
          <ConfirmButton
            label={t("ship")}
            title={t("shipTitle", { number: transfer.number })}
            body={t("shipBody")}
            disabled={s === "draft" && role !== null}
            busy={action.busy === "ship"}
            onConfirm={() => action.go("ship")}
          />
          <ConfirmButton
            label={td("cancel")}
            title={td("cancelTitle", { number: transfer.number })}
            body={td("cancelBody")}
            danger
            busy={action.busy === "cancel"}
            onConfirm={() => action.go("cancel")}
          />
        </>
      ) : null}
      {s === "in_transit" && canWrite ? (
        <>
          <Link href={`/app/scan?task=transfer_confirm&id=${transfer.id}`} className="button button-secondary">
            {t("confirmByScan")}
          </Link>
          <ConfirmButton
            label={t("receiveAll")}
            title={t("receiveAllTitle", { number: transfer.number })}
            body={transfer.re_qc ? t("receiveBodyQc") : t("receiveBody")}
            busy={action.busy === "receive"}
            onConfirm={() => action.go("receive", { only_confirmed: false })}
          />
          {confirmed ? (
            <ConfirmButton
              label={t("receiveConfirmed")}
              title={t("receiveConfirmedTitle", { number: transfer.number })}
              body={t("receiveConfirmedBody")}
              busy={action.busy === "receive"}
              onConfirm={() => action.go("receive", { only_confirmed: true })}
            />
          ) : null}
        </>
      ) : null}
      {action.error ? <ErrorInline error={action.error} /> : null}
    </>
  );
}

function ErrorInline({ error }: { error: unknown }) {
  return (
    <div className="doc-actions-error">
      <ErrorBanner error={error} />
    </div>
  );
}

function TransferEditor({
  transfer,
  onSaved,
  extra,
  notice = null,
}: {
  transfer: Transfer | null;
  onSaved: (t: Transfer) => void;
  extra: React.ReactNode;
  notice?: React.ReactNode;
}) {
  const t = useTranslations("ops.transfers");
  const td = useTranslations("ops.doc");
  const router = useRouter();
  const places = usePlaces();
  const initial = useMemo<Draft>(
    () =>
      transfer
        ? toDraft(transfer, places.facilityCode)
        : { from: null, from_store_id: places.defaultStore?.id ?? "", to: null, to_store_id: places.defaultStore?.id ?? "", reason: "", lines: [blankLine()] },
    [transfer, places],
  );
  const [draft, setDraft] = useState<Draft | null>(null);
  const current = draft ?? initial;
  const update = (patch: Partial<Draft>) => setDraft((d) => ({ ...(d ?? initial), ...patch }));
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const dirty = transfer === null || JSON.stringify(toBody(current)) !== JSON.stringify(toBody(initial));
  const qcId = useId();

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      if (transfer === null) {
        const created = await api<Transfer>(BASE, { method: "POST", body: toBody(current) });
        router.replace(`/app/transfers/${created.id}`);
      } else {
        onSaved(await api<Transfer>(`${BASE}/${transfer.id}`, { method: "PUT", body: toBody(current), version: transfer.version }));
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
      back={{ href: "/app/transfers", label: t("back") }}
      title={transfer?.number ?? t("new")}
      status={transfer?.status}
      lastError={transfer?.last_error}
      actions={dirty ? null : extra}
    >
      {notice}
      {transfer ? (
        <Facts
          items={[
            [t("kind"), t(`kinds.${transfer.kind}`)],
            [t("route"), <span key="r" className="code">{transfer.route_code}</span>],
            [t("approval"), transfer.requires_approval_role ? t(`roles.${transfer.requires_approval_role}` as never) : t("noApproval")],
            [t("reQc"), transfer.re_qc ? t("yes") : t("no")],
          ]}
        />
      ) : null}
      {dirty && transfer ? <p className="field-hint">{td("saveFirst")}</p> : null}
      <form className="doc-form" onSubmit={(e) => void save(e)}>
        <ErrorBanner error={saveError} />
        <div className="form-grid">
          <Picker label={t("fromFacility")} value={current.from} required resource="catalog/v1/facilities" toOption={facilityOption} onChange={(from) => update({ from })} />
          <StoreSelect label={t("fromStore")} value={current.from_store_id} stores={places.stores} onChange={(from_store_id) => update({ from_store_id })} />
          <Picker label={t("toFacility")} value={current.to} required resource="catalog/v1/facilities" toOption={facilityOption} onChange={(to) => update({ to })} />
          <StoreSelect label={t("toStore")} value={current.to_store_id} stores={places.stores} onChange={(to_store_id) => update({ to_store_id })} />
          <TextField label={t("reason")} hint={t("reasonHint")} value={current.reason} max={200} onChange={(reason) => update({ reason })} />
        </div>
        <TransferScan
          fromFacilityId={current.from?.id ?? null}
          fromStoreId={current.from_store_id}
          lines={current.lines}
          onFrom={(from, from_store_id) => update({ from, from_store_id })}
          onAdd={(scanned) => {
            const last = current.lines.at(-1);
            const reuse = last !== undefined && isBlank(last);
            setDraft((d) => {
              const lines = (d ?? initial).lines;
              const line: Line = { ...blankLine(), ...scanned, info: null };
              const tail = lines.at(-1);
              return { ...(d ?? initial), lines: tail && isBlank(tail) ? [...lines.slice(0, -1), line] : [...lines, line] };
            });
            return reuse ? current.lines.length : current.lines.length + 1;
          }}
        />
        <LineEditor<Line>
          lines={current.lines}
          blank={blankLine}
          onChange={(apply) => setDraft((d) => ({ ...(d ?? initial), lines: apply((d ?? initial).lines) }))}
          extra={(line, set) => (
            <>
              {line.code ? (
                <p className="field-hint">
                  {t("chosenItem")} <span className="code">{line.code}</span>
                </p>
              ) : null}
              <div className="field">
                <label htmlFor={`${qcId}-${line.key}`} className="field-label">
                  {t("qcStatus")}
                </label>
                <select
                  id={`${qcId}-${line.key}`}
                  className="select"
                  value={line.qc_status}
                  onChange={(e) => set({ qc_status: e.target.value as Line["qc_status"] })}
                >
                  <option value="passed">{t("qc.passed")}</option>
                  <option value="pending">{t("qc.pending")}</option>
                  <option value="failed">{t("qc.failed")}</option>
                </select>
              </div>
            </>
          )}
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

function TransferDetail({
  transfer,
  waiting,
  actions,
  notice,
}: {
  transfer: Transfer;
  waiting: boolean;
  actions: React.ReactNode;
  notice: React.ReactNode;
}) {
  const t = useTranslations("ops.transfers");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  const td = useTranslations("ops.doc");
  const dates = useDates();
  const places = usePlaces();
  return (
    <DocFrame
      back={{ href: "/app/transfers", label: t("back") }}
      title={transfer.number}
      status={transfer.status}
      waiting={waiting}
      lastError={transfer.last_error}
      actions={actions}
    >
      {notice}
      <Facts
        items={[
          [t("kind"), t(`kinds.${transfer.kind}`)],
          [t("from"), <span key="f" className="code">{places.facilityCode(transfer.from_facility_id)} / {places.storeCode(transfer.from_store_id)}</span>],
          [t("to"), <span key="t" className="code">{places.facilityCode(transfer.to_facility_id)} / {places.storeCode(transfer.to_store_id)}</span>],
          [t("route"), <span key="r" className="code">{transfer.route_code}</span>],
          [t("reason"), transfer.reason ?? "—"],
          [td("createdBy"), <ActedBy key="c" id={transfer.created_by} at={transfer.created_at} date={dates.dateTime} />],
          ...(transfer.approved_by ? ([[td("approvedBy"), <Person key="a" id={transfer.approved_by} />]] as [string, React.ReactNode][]) : []),
          [t("shippedAt"), dates.dateTime(transfer.shipped_at)],
          [t("receivedAt"), dates.dateTime(transfer.received_at)],
        ]}
      />
      {transfer.inspection_id ? (
        <p>
          <Link href={`/app/qc/${transfer.inspection_id}`} className="link">
            {t("openInspection")}
          </Link>
        </p>
      ) : null}
      <table className="data-table">
        <caption className="section-title">{tc("lines")}</caption>
        <thead>
          <tr>
            <th scope="col">#</th>
            <th scope="col">{tc("sku")}</th>
            <th scope="col">{tc("code")}</th>
            <th scope="col">{t("qcStatus")}</th>
            <th scope="col">{tc("quantity")}</th>
          </tr>
        </thead>
        <tbody>
          {(transfer.lines ?? []).map((l) => (
            <tr key={l.line_no}>
              <td data-label="#">{l.line_no}</td>
              <td data-label={tc("sku")}>
                <SkuLink id={l.sku_id} code={l.sku_code} />
              </td>
              <td data-label={tc("code")}>{l.code ? <StockCodeLink code={l.code} /> : t("fefoPick")}</td>
              <td data-label={t("qcStatus")}>{t(`qc.${l.qc_status}`)}</td>
              <td data-label={tc("quantity")}>{qty(l.quantity)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {(transfer.transit ?? []).length > 0 ? (
        <table className="data-table">
          <caption className="section-title">{t("transit")}</caption>
          <thead>
            <tr>
              <th scope="col">{tc("code")}</th>
              <th scope="col">{tc("quantity")}</th>
              <th scope="col">{t("qcStatus")}</th>
              <th scope="col">{tc("status")}</th>
              <th scope="col">{t("confirmed")}</th>
            </tr>
          </thead>
          <tbody>
            {(transfer.transit ?? []).map((x) => (
              <tr key={x.id}>
                <td data-label={tc("code")}>
                  <StockCodeLink code={x.code} />
                </td>
                <td data-label={tc("quantity")}>{qty(x.quantity)}</td>
                <td data-label={t("qcStatus")}>{t(`qc.${x.qc_status}` as never)}</td>
                <td data-label={tc("status")}>{x.status === "received" ? t("transitReceived") : t("transitOpen")}</td>
                <td data-label={t("confirmed")}>
                  <ActedBy id={x.confirmed_by} at={x.confirmed_at} date={dates.dateTime} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </DocFrame>
  );
}

export function RoutesView({ canEdit }: { canEdit: boolean }) {
  const t = useTranslations("ops.routes");
  const tt = useTranslations("ops.transfers");
  const places = usePlaces();
  const { data, setData, error, reload } = useLoad<Route[]>("workflow/v1/transfer-routes");
  const [actionError, setActionError] = useState<unknown>(null);

  async function toggle(route: Route) {
    setActionError(null);
    const { id, version, ...rest } = route;
    const body = Object.fromEntries(
      Object.entries(rest).filter(([k]) => !["created_by", "updated_by", "created_at", "updated_at"].includes(k)),
    );
    try {
      const saved = await api<Route>(`workflow/v1/transfer-routes/${id}`, { method: "PUT", body: { ...body, enabled: !route.enabled }, version });
      setData((list) => (list ?? []).map((r) => (r.id === id ? saved : r)));
    } catch (failure) {
      setActionError(failure);
    }
  }

  const end = (kind: string | null, store: string | null, facility: string | null) =>
    [kind ? t("kind", { kind }) : null, store ? places.storeCode(store) : null, facility ? `${places.facilityCode(facility)}/…` : null]
      .filter(Boolean)
      .join(" · ") || t("any");

  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  return (
    <section className="resource" aria-label={t("title")}>
      <p className="field-hint">{t("hint")}</p>
      <ErrorBanner error={actionError} />
      <table className="data-table">
        <thead>
          <tr>
            <th scope="col">{t("code")}</th>
            <th scope="col">{t("from")}</th>
            <th scope="col">{t("to")}</th>
            <th scope="col">{tt("approval")}</th>
            <th scope="col">{tt("reQc")}</th>
            <th scope="col">{t("reverse")}</th>
            <th scope="col">{t("enabled")}</th>
            {canEdit ? (
              <th scope="col">
                <span className="visually-hidden">{t("actions")}</span>
              </th>
            ) : null}
          </tr>
        </thead>
        <tbody>
          {data.map((r) => (
            <tr key={r.id} data-inactive={!r.enabled || undefined}>
              <td data-label={t("code")}>
                <span className="code">{r.code}</span>
                <span className="cell-meta">{r.name}</span>
              </td>
              <td data-label={t("from")}>{end(r.src_store_kind, r.src_store_id, r.src_facility_id)}</td>
              <td data-label={t("to")}>{end(r.dst_store_kind, r.dst_store_id, r.dst_facility_id)}</td>
              <td data-label={tt("approval")}>{r.requires_approval_role ? tt(`roles.${r.requires_approval_role}`) : tt("noApproval")}</td>
              <td data-label={tt("reQc")}>{r.re_qc ? tt("yes") : tt("no")}</td>
              <td data-label={t("reverse")}>{r.allow_reverse ? tt("yes") : tt("no")}</td>
              <td data-label={t("enabled")}>
                <span className={`badge badge-${r.enabled ? "ok" : "muted"}`}>{r.enabled ? t("on") : t("off")}</span>
              </td>
              {canEdit ? (
                <td className="row-actions">
                  <IconButton icon={r.enabled ? "deactivate" : "activate"} label={r.enabled ? t("disable") : t("enable")} onClick={() => void toggle(r)} />
                </td>
              ) : null}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
