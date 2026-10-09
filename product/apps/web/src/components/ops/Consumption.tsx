"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useId, useMemo, useState } from "react";
import { api, type Paged } from "@/lib/api";
import { editableQty, isQuantity, useAction, useDates, useDocument, useLoad, usePlaces, useQty } from "./data";
import { DocFrame } from "./DocFrame";
import { DocList } from "./DocList";
import type { Sku } from "../catalog/types";
import { SkuLink, StockCodeLink, TraceLink } from "./StockLinks";
import { LineEditor, newLine, type LineBase } from "./LineEditor";
import type { Issue, PlaceStep, Recipe, Requirements, WorkflowSettings } from "./types";
import { ActedBy, ConfirmButton, ErrorBanner, StatusCell, Facts, facilityOption, Loading, Picker, StoreSelect, TextField, type Option } from "./ui";

const BASE = "workflow/v1/issues";
const RECIPES = "workflow/v1/recipes";
const STATUSES = [
  "draft",
  "submitted",
  "reserving",
  "approved",
  "fulfilling",
  "partially_fulfilled",
  "fulfilled",
  "releasing",
  "closed",
  "expired",
  "cancelled",
];

export function IssuesList({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("ops.issues");
  const tc = useTranslations("ops.cols");
  const dates = useDates();
  const qty = useQty();
  return (
    <DocList<Issue>
      resource={BASE}
      label={t("list")}
      statuses={STATUSES}
      searchLabel={t("search")}
      empty={{ title: t("emptyTitle"), body: t("emptyBody") }}
      create={canWrite ? { href: "/app/consumption/new", label: t("new") } : undefined}
      href={(r) => `/app/consumption/${r.id}`}
      number={(r) => r.number}
      columns={[
        { key: "number", label: tc("number"), render: (r) => r.number },
        { key: "status", label: tc("status"), render: (r) => <StatusCell status={r.status} /> },
        { key: "facility", label: tc("facility"), render: (r) => <span className="code">{r.facility_code}</span> },
        {
          key: "makes",
          label: t("makes"),
          render: (r) => (r.produce_sku_code ? <span>{qty(r.produce_quantity)} <span className="code">{r.produce_sku_code}</span></span> : "—"),
        },
        { key: "cc", label: t("costCenter"), render: (r) => r.cost_center ?? "—" },
        { key: "needed", label: t("neededBy"), render: (r) => dates.date(r.needed_by), filter: { kind: "date" } },
        { key: "lines", label: tc("lines"), render: (r) => r.line_count, filter: { kind: "number" } },
        { key: "created", label: tc("created"), render: (r) => dates.dateTime(r.created_at), filter: { kind: "date" } },
      ]}
    />
  );
}

type Line = LineBase;
const blankLine = () => newLine<Line>({});

interface Draft {
  facility: Option | null;
  store_id: string;
  strategy: "fefo" | "fifo";
  cost_center: string;
  needed_by: string;
  notes: string;
  /** materials: lines typed in; product: lines from the product's active recipe */
  mode: "materials" | "product";
  product: Option | null;
  produce_quantity: string;
  lines: Line[];
}

const toDraft = (r: Issue): Draft => ({
  facility: { id: r.facility_id, label: r.facility_code },
  store_id: r.store_id ?? "",
  strategy: r.strategy,
  cost_center: r.cost_center ?? "",
  needed_by: r.needed_by ?? "",
  notes: r.notes ?? "",
  mode: r.produce_sku_id ? "product" : "materials",
  product: r.produce_sku_id ? { id: r.produce_sku_id, label: r.produce_sku_code ?? "?", meta: r.recipe_code ?? "" } : null,
  produce_quantity: r.produce_quantity ? editableQty(r.produce_quantity) : "",
  lines: r.produce_sku_id
    ? [blankLine()]
    : (r.lines ?? []).map((l) => ({ key: `${l.line_no}`, sku: { id: l.sku_id, label: l.sku_code }, info: null, quantity: editableQty(l.quantity) })),
});

const toBody = (d: Draft) => ({
  facility_id: d.facility?.id,
  store_id: d.store_id || null,
  strategy: d.strategy,
  cost_center: d.cost_center.trim() || null,
  needed_by: d.needed_by || null,
  notes: d.notes.trim() || null,
  ...(d.mode === "product"
    ? { produce: { sku_id: d.product?.id, quantity: d.produce_quantity.trim() }, lines: [] }
    : { lines: d.lines.map((l) => ({ sku_id: l.sku?.id, quantity: l.quantity.trim() })) }),
});

/** A product with an active recipe, picked from the recipes list (the option id is the product's SKU id). */
const recipeProductOption = (row: never): Option => {
  const r = row as Recipe;
  return { id: r.output_sku_id, label: r.output_sku_code, meta: `${r.output_sku_name} · ${r.code}` };
};

interface ViewProps {
  id: string;
  userId: string;
  canWrite: boolean;
  canApprove: boolean;
}

export function IssueView({ id, userId, canWrite, canApprove }: ViewProps) {
  const isNew = id === "new";
  const { data, setData, error, reload, waiting } = useDocument<Issue>(isNew ? null : `${BASE}/${id}`);
  const { data: settings } = useLoad<WorkflowSettings>("workflow/v1/settings");
  if (isNew) return <IssueEditor issue={null} onSaved={() => undefined} />;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  if (data.status === "draft" && canWrite) return <IssueEditor issue={data} onSaved={setData} />;
  return (
    <IssueDetail issue={data} waiting={waiting} onChange={setData} userId={userId} canWrite={canWrite} canApprove={canApprove} settings={settings} />
  );
}

function IssueEditor({ issue, onSaved }: { issue: Issue | null; onSaved: (r: Issue) => void }) {
  const t = useTranslations("ops.issues");
  const td = useTranslations("ops.doc");
  const router = useRouter();
  const places = usePlaces();
  const strategyId = useId();
  const initial = useMemo<Draft>(
    () =>
      issue
        ? toDraft(issue)
        : {
            facility: null,
            store_id: "",
            strategy: "fefo",
            cost_center: "",
            needed_by: "",
            notes: "",
            mode: "materials",
            product: null,
            produce_quantity: "",
            lines: [blankLine()],
          },
    [issue],
  );
  const { data: active } = useLoad<Paged<Recipe>>(RECIPES, { status: "active", limit: 1 });
  const recipesOn = (active?.total ?? 0) > 0;
  const [draft, setDraft] = useState<Draft>(initial);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const action = useAction<Issue>(onSaved);
  const dirty = issue === null || JSON.stringify(toBody(draft)) !== JSON.stringify(toBody(initial));

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      if (issue === null) {
        const created = await api<Issue>(BASE, { method: "POST", body: toBody(draft) });
        router.replace(`/app/consumption/${created.id}`);
      } else {
        const saved = await api<Issue>(`${BASE}/${issue.id}`, { method: "PUT", body: toBody(draft), version: issue.version });
        onSaved(saved);
        setDraft(toDraft(saved));
      }
    } catch (failure) {
      setSaveError(failure);
    } finally {
      setSaving(false);
    }
  }

  return (
    <DocFrame
      back={{ href: "/app/consumption", label: t("back") }}
      title={issue?.number ?? t("new")}
      status={issue?.status}
      lastError={issue?.last_error}
      actionError={action.error}
      actions={
        issue ? (
          <>
            <ConfirmButton
              label={t("submit")}
              title={t("submitTitle", { number: issue.number })}
              body={t("submitBody")}
              disabled={dirty || issue.line_count === 0}
              busy={action.busy === "submit"}
              onConfirm={() => action.run("submit", `${BASE}/${issue.id}/submit`, undefined, issue.version)}
            />
            <ConfirmButton
              label={td("cancel")}
              title={td("cancelTitle", { number: issue.number })}
              body={td("cancelBody")}
              danger
              busy={action.busy === "cancel"}
              onConfirm={() => action.run("cancel", `${BASE}/${issue.id}/cancel`, undefined, issue.version)}
            />
          </>
        ) : null
      }
    >
      {dirty && issue ? <p className="field-hint">{td("saveFirst")}</p> : null}
      <form className="doc-form" onSubmit={(e) => void save(e)}>
        <ErrorBanner error={saveError} />
        <div className="form-grid">
          <Picker
            label={t("facility")}
            hint={t("facilityHint")}
            value={draft.facility}
            required
            resource="catalog/v1/facilities"
            toOption={facilityOption}
            onChange={(facility) => setDraft((d) => ({ ...d, facility }))}
          />
          <StoreSelect
            label={t("store")}
            value={draft.store_id}
            stores={places.stores.filter((s) => s.allocatable)}
            emptyLabel={t("anyStore")}
            onChange={(store_id) => setDraft((d) => ({ ...d, store_id }))}
          />
          <div className="field">
            <label htmlFor={strategyId} className="field-label">
              {t("strategy")}
            </label>
            <select
              id={strategyId}
              className="select"
              value={draft.strategy}
              aria-describedby={`${strategyId}-hint`}
              onChange={(e) => setDraft((d) => ({ ...d, strategy: e.target.value as Draft["strategy"] }))}
            >
              <option value="fefo">{t("fefo")}</option>
              <option value="fifo">{t("fifo")}</option>
            </select>
            <p id={`${strategyId}-hint`} className="field-hint">
              {t("strategyHint")}
            </p>
          </div>
          <TextField label={t("costCenter")} value={draft.cost_center} max={200} onChange={(cost_center) => setDraft((d) => ({ ...d, cost_center }))} />
          <TextField label={t("neededBy")} type="date" value={draft.needed_by} onChange={(needed_by) => setDraft((d) => ({ ...d, needed_by }))} />
          <TextField label={t("notes")} value={draft.notes} max={2000} onChange={(notes) => setDraft((d) => ({ ...d, notes }))} />
        </div>
        {recipesOn || draft.mode === "product" ? (
          <fieldset className="fieldset">
            <legend className="section-title">{t("modeTitle")}</legend>
            <div className="choice-row">
              {(["materials", "product"] as const).map((mode) => (
                <label key={mode} className="field-check-inline">
                  <input type="radio" className="checkbox" name="issue-mode" value={mode} checked={draft.mode === mode} onChange={() => setDraft((d) => ({ ...d, mode }))} />
                  <span>{t(mode === "product" ? "modeProduct" : "modeMaterials")}</span>
                </label>
              ))}
            </div>
            <p className="field-hint">{t(draft.mode === "product" ? "modeProductHint" : "modeMaterialsHint")}</p>
          </fieldset>
        ) : null}
        {draft.mode === "product" ? (
          <ProduceFields draft={draft} setDraft={setDraft} />
        ) : (
          <LineEditor<Line> lines={draft.lines} blank={blankLine} onChange={(apply) => setDraft((d) => ({ ...d, lines: apply(d.lines) }))} />
        )}
        <div className="form-actions">
          <button type="submit" className="button button-primary" disabled={saving || !dirty} aria-busy={saving || undefined}>
            {saving ? td("saving") : td("saveDraft")}
          </button>
        </div>
      </form>
    </DocFrame>
  );
}

/** The product to make and how much; shows what its active recipe will issue. */
function ProduceFields({ draft, setDraft }: { draft: Draft; setDraft: React.Dispatch<React.SetStateAction<Draft>> }) {
  const t = useTranslations("ops.issues");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  const amount = draft.produce_quantity.trim();
  const [debounced, setDebounced] = useState(amount);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(amount), 300);
    return () => clearTimeout(timer);
  }, [amount]);
  const ready = draft.product !== null && isQuantity(debounced);
  const { data, error } = useLoad<Requirements>(ready ? `${RECIPES}/requirements` : null, { sku_id: draft.product?.id, quantity: debounced });
  const current = ready ? data : null;

  return (
    <fieldset className="fieldset">
      <legend className="section-title">{t("produceTitle")}</legend>
      <div className="form-grid">
        <Picker
          label={t("product")}
          hint={t("productHint")}
          value={draft.product}
          required
          resource={RECIPES}
          toOption={recipeProductOption}
          onChange={(product) => setDraft((d) => ({ ...d, product }))}
        />
        <TextField
          label={t("produceQuantity")}
          value={draft.produce_quantity}
          required
          max={20}
          onChange={(produce_quantity) => setDraft((d) => ({ ...d, produce_quantity }))}
        />
      </div>
      {ready && error ? <ErrorBanner error={error} /> : null}
      {current && !error ? (
        <table className="data-table">
          <caption className="section-title">{t("needs", { recipe: current.recipe_code })}</caption>
          <thead>
            <tr>
              <th scope="col">{tc("sku")}</th>
              <th scope="col">{t("inProduct")}</th>
              <th scope="col">{t("wastage")}</th>
              <th scope="col">{t("toIssue")}</th>
            </tr>
          </thead>
          <tbody>
            {current.lines.map((l) => (
              <tr key={l.sku_id}>
                <td data-label={tc("sku")} className="code">
                  {l.sku_code}
                </td>
                <td data-label={t("inProduct")}>
                  {qty(l.quantity)} {l.base_uom_code}
                </td>
                <td data-label={t("wastage")}>
                  {qty(l.wastage_quantity)} {l.base_uom_code}
                </td>
                <td data-label={t("toIssue")}>
                  <strong>
                    {qty(l.total_quantity)} {l.base_uom_code}
                  </strong>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="field-hint">{t("needsHint")}</p>
      )}
    </fieldset>
  );
}

/** Where stock sits: its exact place and store, then each level from the outermost down to it. */
function PlaceCell({
  label,
  facilityId,
  storeId,
  location,
  places,
}: {
  label: string;
  facilityId: string;
  storeId: string;
  location: PlaceStep[] | undefined;
  places: ReturnType<typeof usePlaces>;
}) {
  const t = useTranslations("ops.issues");
  const tf = useTranslations("catalog.facilities");
  const steps = location ?? [];
  const here = steps.at(-1)?.code ?? places.facilityCode(facilityId);
  return (
    <td data-label={label} className="place-cell">
      <span className="code">
        {here} / {places.storeCode(storeId)}
      </span>
      {steps.length > 0 ? (
        <ol className="place-path cell-meta" aria-label={t("placePath")}>
          {steps.map((s) => {
            const type = places.facilityType(s.id);
            const level = type ? tf(`types.${type}`) : null;
            const named = level !== null && s.name.toLocaleLowerCase().startsWith(level.toLocaleLowerCase());
            return (
              <li key={s.id}>
                {level && !named ? <span className="place-level">{level}</span> : null}
                {s.name}
              </li>
            );
          })}
        </ol>
      ) : null}
    </td>
  );
}

function IssueDetail({
  issue,
  waiting,
  onChange,
  userId,
  canWrite,
  canApprove,
  settings,
}: {
  issue: Issue;
  waiting: boolean;
  onChange: (i: Issue) => void;
  userId: string;
  canWrite: boolean;
  canApprove: boolean;
  settings: WorkflowSettings | null;
}) {
  const t = useTranslations("ops.issues");
  const td = useTranslations("ops.doc");
  const tc = useTranslations("ops.cols");
  const ti = useTranslations("ops.inventory");
  const qty = useQty();
  const dates = useDates();
  const places = usePlaces();
  const action = useAction<Issue>(onChange);
  const [days, setDays] = useState("7");
  const s = issue.status;
  const holding = s === "approved" || s === "partially_fulfilled";
  const own = issue.created_by === userId && settings !== null && !settings.allow_self_approval;
  const picked = (issue.reservations ?? []).some((r) => r.status === "active" && Number(r.picked_quantity) > 0);
  const path = `${BASE}/${issue.id}`;
  const v = issue.version;
  const wastage = issue.recipe_id !== null || (issue.lines ?? []).some((l) => Number(l.wastage_quantity) > 0);

  const actions = (
    <>
      {s === "submitted" && canApprove ? (
        <ConfirmButton
          label={t("approve")}
          title={t("approveTitle", { number: issue.number })}
          body={t("approveBody")}
          disabled={own}
          busy={action.busy === "approve"}
          onConfirm={() => action.run("approve", `${path}/approve`, undefined, v)}
        />
      ) : null}
      {holding && canWrite ? (
        <>
          <Link href={`/app/scan?task=pick&id=${issue.id}`} className="button button-secondary">
            {t("pickByScan")}
          </Link>
          <ConfirmButton
            label={t("fulfilAll")}
            title={t("fulfilAllTitle", { number: issue.number })}
            body={t("fulfilAllBody")}
            busy={action.busy === "fulfil"}
            onConfirm={() => action.run("fulfil", `${path}/fulfill`, { only_picked: false }, v)}
          />
          {picked ? (
            <ConfirmButton
              label={t("fulfilPicked")}
              title={t("fulfilPickedTitle", { number: issue.number })}
              body={t("fulfilPickedBody")}
              busy={action.busy === "fulfilPicked"}
              onConfirm={() => action.run("fulfilPicked", `${path}/fulfill`, { only_picked: true }, v)}
            />
          ) : null}
        </>
      ) : null}
      {s === "partially_fulfilled" && canWrite ? (
        <ConfirmButton
          label={t("close")}
          title={t("closeTitle", { number: issue.number })}
          body={t("closeBody")}
          danger
          busy={action.busy === "close"}
          onConfirm={() => action.run("close", `${path}/close`, undefined, v)}
        />
      ) : null}
      {(s === "submitted" && canWrite) || (s === "approved" && canApprove) ? (
        <ConfirmButton
          label={td("cancel")}
          title={td("cancelTitle", { number: issue.number })}
          body={s === "approved" ? t("cancelApprovedBody") : td("cancelBody")}
          danger
          busy={action.busy === "cancel"}
          onConfirm={() => action.run("cancel", `${path}/cancel`, undefined, v)}
        />
      ) : null}
    </>
  );

  return (
    <DocFrame
      back={{ href: "/app/consumption", label: t("back") }}
      title={issue.number}
      status={s}
      waiting={waiting}
      lastError={issue.last_error}
      actionError={action.error}
      actions={actions}
    >
      {s === "submitted" && canApprove && own ? (
        <p className="banner banner-warning" role="note">
          {t("ownIssue")}
        </p>
      ) : null}
      <Facts
        items={[
          ...(issue.produce_sku_id
            ? ([
                [
                  t("makes"),
                  <span key="m">
                    {qty(issue.produce_quantity)} <span className="code">{issue.produce_sku_code}</span>
                  </span>,
                ],
                [t("recipe"), <span key="r" className="code">{issue.recipe_code ?? "—"}</span>],
              ] as [string, React.ReactNode][])
            : []),
          ...(issue.customer_order_id
            ? ([
                [
                  t("customerOrder"),
                  <Link key="co" href={`/app/customer-orders/${issue.customer_order_id}`}>
                    {issue.customer_order_number ?? "—"}
                  </Link>,
                ],
              ] as [string, React.ReactNode][])
            : []),
          [t("facility"), <span key="f" className="code">{issue.facility_code}</span>],
          [t("store"), issue.store_id ? <span className="code">{places.storeCode(issue.store_id)}</span> : t("anyStore")],
          [t("strategy"), issue.strategy === "fefo" ? t("fefo") : t("fifo")],
          [t("costCenter"), issue.cost_center ?? "—"],
          [t("neededBy"), dates.date(issue.needed_by)],
          [td("createdBy"), <ActedBy key="c" id={issue.created_by} at={issue.created_at} date={dates.dateTime} />],
          [t("approvedAt"), <ActedBy key="a" id={issue.approved_by} at={issue.approved_at} date={dates.dateTime} />],
          [t("reservedUntil"), issue.reserved_until ? dates.dateTime(issue.reserved_until) : holding ? t("untilUsed") : "—"],
          [t("notes"), issue.notes ?? "—"],
        ]}
      />
      {holding && canApprove && issue.reserved_until ? (
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            void action.run("extend", `${path}/extend`, { days: Number(days) }, v);
          }}
        >
          <TextField label={t("extendDays")} type="number" max={90} value={days} onChange={setDays} />
          <button type="submit" className="button button-secondary" disabled={action.busy === "extend"}>
            {t("extend")}
          </button>
        </form>
      ) : null}
      <table className="data-table">
        <caption className="section-title">{tc("lines")}</caption>
        <thead>
          <tr>
            <th scope="col">#</th>
            <th scope="col">{tc("sku")}</th>
            <th scope="col">{tc("quantity")}</th>
            {wastage ? <th scope="col">{t("wastageIncluded")}</th> : null}
            <th scope="col">{t("fulfilled")}</th>
          </tr>
        </thead>
        <tbody>
          {(issue.lines ?? []).map((l) => (
            <tr key={l.line_no}>
              <td data-label="#">{l.line_no}</td>
              <td data-label={tc("sku")}>
                <SkuLink id={l.sku_id} code={l.sku_code} />
              </td>
              <td data-label={tc("quantity")}>{qty(l.quantity)}</td>
              {wastage ? <td data-label={t("wastageIncluded")}>{qty(l.wastage_quantity)}</td> : null}
              <td data-label={t("fulfilled")}>{qty(l.fulfilled_quantity)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {ISSUED_STATES.includes(s) && (issue.lines ?? []).some((l) => Number(l.fulfilled_quantity) > 0) ? (
        <ActualWastage issue={issue} canWrite={canWrite} onChange={onChange} />
      ) : null}
      {(issue.consumed ?? []).length > 0 ? (
        <section aria-labelledby="consumed-title">
          <h3 id="consumed-title" className="section-title">
            {t("consumed")}
          </h3>
          <p className="field-hint">{t("consumedHint")}</p>
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">{tc("sku")}</th>
                <th scope="col">{tc("code")}</th>
                <th scope="col">{t("consumedKind")}</th>
                <th scope="col">{tc("place")}</th>
                <th scope="col">{t("issuedQty")}</th>
                <th scope="col">{t("expiry")}</th>
                <th scope="col">{t("issuedAt")}</th>
              </tr>
            </thead>
            <tbody>
              {(issue.consumed ?? []).map((c) => (
                <tr key={c.stock_item_id}>
                  <td data-label={tc("sku")}>
                    <SkuLink id={c.sku_id} code={c.sku_code} />
                  </td>
                  <td data-label={tc("code")}>
                    <TraceLink id={c.stock_item_id} code={c.code} />
                  </td>
                  <td data-label={t("consumedKind")}>{ti(`kinds.${c.item_kind}`)}</td>
                  <PlaceCell label={tc("place")} facilityId={c.facility_id} storeId={c.store_id} location={c.location} places={places} />
                  <td data-label={t("issuedQty")}>{qty(c.quantity)}</td>
                  <td data-label={t("expiry")}>{dates.date(c.expiry_date)}</td>
                  <td data-label={t("issuedAt")}>{dates.dateTime(c.last_issued_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}
      {issue.produce_sku_id ? <ProductionOutput issue={issue} canWrite={canWrite} onChange={onChange} /> : null}
      {(issue.reservations ?? []).length > 0 ? (
        <table className="data-table">
          <caption className="section-title">{t("reservations")}</caption>
          <thead>
            <tr>
              <th scope="col">{tc("code")}</th>
              <th scope="col">{tc("place")}</th>
              <th scope="col">{t("reserved")}</th>
              <th scope="col">{t("open")}</th>
              <th scope="col">{t("picked")}</th>
              <th scope="col">{t("expiry")}</th>
              <th scope="col">{tc("status")}</th>
            </tr>
          </thead>
          <tbody>
            {(issue.reservations ?? []).map((r) => (
              <tr key={r.id}>
                <td data-label={tc("code")}>
                  <StockCodeLink code={r.code} />
                </td>
                <PlaceCell label={tc("place")} facilityId={r.facility_id} storeId={r.store_id} location={r.location} places={places} />
                <td data-label={t("reserved")}>{qty(r.quantity)}</td>
                <td data-label={t("open")}>{qty(r.open_quantity)}</td>
                <td data-label={t("picked")}>{r.status === "active" ? qty(r.picked_quantity) : "—"}</td>
                <td data-label={t("expiry")}>{dates.date(r.expiry_date)}</td>
                <td data-label={tc("status")}>{t(`reservationStatus.${r.status}` as never)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </DocFrame>
  );
}

const today = () => new Date().toISOString().slice(0, 10);
const WASTED = /^\d{1,12}(\.\d{1,6})?$/;
const ISSUED_STATES = ["partially_fulfilled", "fulfilled", "closed"];

/** The recipe's wastage for a line in proportion to what was issued (half issued → half the wastage). */
export function expectedWaste(line: { quantity: string; wastage_quantity: string; fulfilled_quantity: string }): number {
  const asked = Number(line.quantity);
  return asked > 0 ? (Number(line.wastage_quantity) * Number(line.fulfilled_quantity)) / asked : 0;
}

/** What was really wasted of each issued line, against what the recipe expected; editable until changed again. */
function ActualWastage({ issue, canWrite, onChange }: { issue: Issue; canWrite: boolean; onChange: (i: Issue) => void }) {
  const t = useTranslations("ops.issues");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  const dates = useDates();
  const action = useAction<Issue>(onChange);
  const lines = useMemo(() => (issue.lines ?? []).filter((l) => Number(l.fulfilled_quantity) > 0), [issue.lines]);
  const recorded = useMemo(
    () => Object.fromEntries(lines.map((l) => [l.line_no, { wasted: l.wasted_quantity === null ? "" : editableQty(l.wasted_quantity), notes: l.wastage_notes ?? "" }])),
    [lines],
  );
  const [draft, setDraft] = useState(recorded);
  useEffect(() => setDraft(recorded), [recorded]);

  const changed = lines.filter((l) => {
    const d = draft[l.line_no];
    const was = recorded[l.line_no];
    return d && was && d.wasted.trim() !== "" && (d.wasted.trim() !== was.wasted || d.notes.trim() !== was.notes);
  });
  const invalid = lines.some((l) => {
    const v = draft[l.line_no]?.wasted.trim() ?? "";
    return v !== "" && (!WASTED.test(v) || Number(v) > Number(l.fulfilled_quantity));
  });
  const set = (line: number, patch: Partial<{ wasted: string; notes: string }>) =>
    setDraft((d) => ({ ...d, [line]: { wasted: "", notes: "", ...d[line], ...patch } }));

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (invalid || changed.length === 0) return;
    await action.run(
      "wastage",
      `${BASE}/${issue.id}/wastage`,
      { lines: changed.map((l) => ({ line_no: l.line_no, wasted_quantity: draft[l.line_no]!.wasted.trim(), notes: draft[l.line_no]!.notes.trim() || null })) },
      issue.version,
      "PUT",
    );
  }

  return (
    <section aria-labelledby="wastage-title">
      <h3 id="wastage-title" className="section-title">
        {t("actualTitle")}
      </h3>
      <p className="field-hint">
        {t("actualHint")}{" "}
        <Link href="/app/consumption/wastage" className="link">
          {t("actualReport")}
        </Link>
      </p>
      <form onSubmit={(e) => void save(e)}>
        <ErrorBanner error={action.error} />
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">{tc("sku")}</th>
                <th scope="col">{t("issuedQty")}</th>
                <th scope="col">{t("expectedWaste")}</th>
                <th scope="col">{t("wasted")}</th>
                <th scope="col">{t("difference")}</th>
                <th scope="col">{t("wastageNotes")}</th>
                <th scope="col">{t("wastageRecorded")}</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => {
                const d = draft[l.line_no] ?? { wasted: "", notes: "" };
                const expected = expectedWaste(l);
                const value = d.wasted.trim();
                const bad = value !== "" && (!WASTED.test(value) || Number(value) > Number(l.fulfilled_quantity));
                const diff = value !== "" && !bad ? Number(value) - expected : null;
                return (
                  <tr key={l.line_no}>
                    <td data-label={tc("sku")}>
                      <SkuLink id={l.sku_id} code={l.sku_code} />
                    </td>
                    <td data-label={t("issuedQty")}>{qty(l.fulfilled_quantity)}</td>
                    <td data-label={t("expectedWaste")}>{qty(expected.toFixed(6))}</td>
                    <td data-label={t("wasted")}>
                      {canWrite ? (
                        <input
                          className="input wastage-input"
                          inputMode="decimal"
                          autoComplete="off"
                          aria-label={t("wastedFor", { sku: l.sku_code })}
                          aria-invalid={bad || undefined}
                          title={bad ? t("wastedTooMuch", { issued: qty(l.fulfilled_quantity) }) : undefined}
                          value={d.wasted}
                          onChange={(e) => set(l.line_no, { wasted: e.target.value })}
                        />
                      ) : (
                        qty(l.wasted_quantity)
                      )}
                    </td>
                    <td data-label={t("difference")}>
                      {diff === null ? "—" : (
                        <span className={diff > 0 ? "text-danger" : diff < 0 ? "text-ok" : undefined}>
                          {diff > 0 ? "+" : ""}
                          {qty(diff.toFixed(6))}
                        </span>
                      )}
                    </td>
                    <td data-label={t("wastageNotes")}>
                      {canWrite ? (
                        <input
                          className="input wastage-notes"
                          maxLength={200}
                          aria-label={t("wastageNotesFor", { sku: l.sku_code })}
                          value={d.notes}
                          onChange={(e) => set(l.line_no, { notes: e.target.value })}
                        />
                      ) : (
                        (l.wastage_notes ?? "—")
                      )}
                    </td>
                    <td data-label={t("wastageRecorded")}>
                      {l.wastage_recorded_at ? <ActedBy id={l.wastage_recorded_by} at={l.wastage_recorded_at} date={dates.dateTime} /> : t("notRecorded")}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {canWrite ? (
          <div className="form-actions">
            <button type="submit" className="button button-primary" disabled={invalid || changed.length === 0 || action.busy === "wastage"} aria-busy={action.busy === "wastage" || undefined}>
              {t("saveWastage")}
            </button>
          </div>
        ) : null}
      </form>
    </section>
  );
}

/** What a production issue made: the product batches received against it, and the form to record more. */
function ProductionOutput({ issue, canWrite, onChange }: { issue: Issue; canWrite: boolean; onChange: (i: Issue) => void }) {
  const t = useTranslations("ops.issues");
  const tc = useTranslations("ops.cols");
  const ti = useTranslations("ops.inventory");
  const qty = useQty();
  const dates = useDates();
  const places = usePlaces();
  const action = useAction<Issue>(onChange);
  const { data: sku } = useLoad<Sku>(issue.produce_sku_id ? `catalog/v1/skus/${issue.produce_sku_id}` : null);
  const outputs = issue.outputs ?? [];
  const made = outputs.reduce((n, o) => n + Number(o.quantity), 0);
  const left = Math.max(0, Number(issue.produce_quantity ?? 0) - made);
  const blank = () => ({ quantity: left > 0 ? editableQty(left.toFixed(6)) : "", lot_code: "", manufacture_date: today(), expiry_date: "", store_id: "" });
  const [draft, setDraft] = useState(blank);
  const lots = sku?.tracking_mode === "lot_quantity";
  const ready = issue.status === "fulfilled" || issue.status === "closed";
  const valid = isQuantity(draft.quantity);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!valid) return;
    const done = await action.run(
      "output",
      `${BASE}/${issue.id}/output`,
      {
        quantity: draft.quantity.trim(),
        lot_code: lots && draft.lot_code.trim() ? draft.lot_code.trim() : null,
        manufacture_date: draft.manufacture_date || null,
        expiry_date: draft.expiry_date || null,
        store_id: draft.store_id || null,
      },
      issue.version,
    );
    if (done) setDraft({ ...blank(), quantity: "" });
  }

  return (
    <section aria-labelledby="output-title">
      <h3 id="output-title" className="section-title">
        {t("output")}
      </h3>
      <p className="field-hint">{ready ? t("outputHint") : t("outputNotYet")}</p>
      {outputs.length > 0 ? (
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">{tc("sku")}</th>
              <th scope="col">{tc("code")}</th>
              <th scope="col">{tc("place")}</th>
              <th scope="col">{t("outputQty")}</th>
              <th scope="col">{ti("qcStatus")}</th>
              <th scope="col">{t("expiry")}</th>
              <th scope="col">{t("recordedAt")}</th>
            </tr>
          </thead>
          <tbody>
            {outputs.map((o) => (
              <tr key={`${o.stock_item_id}-${o.facility_id}-${o.store_id}`}>
                <td data-label={tc("sku")}>
                  <SkuLink id={o.sku_id} code={o.sku_code} />
                </td>
                <td data-label={tc("code")}>
                  <TraceLink id={o.stock_item_id} code={o.code} />
                  <span className="cell-meta">{ti(`kinds.${o.item_kind}`)}</span>
                </td>
                <PlaceCell label={tc("place")} facilityId={o.facility_id} storeId={o.store_id} location={o.location} places={places} />
                <td data-label={t("outputQty")}>{qty(o.quantity)}</td>
                <td data-label={ti("qcStatus")}>
                  <span className={`badge badge-${o.qc_status === "passed" ? "ok" : o.qc_status === "failed" ? "danger" : "primary"}`}>{ti(`qc.${o.qc_status}`)}</span>
                </td>
                <td data-label={t("expiry")}>{dates.date(o.expiry_date)}</td>
                <td data-label={t("recordedAt")}>
                  <ActedBy id={o.recorded_by} at={o.recorded_at} date={dates.dateTime} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      {issue.recording_output ? (
        <p className="banner banner-info" role="status">
          {t("outputRecording")}
        </p>
      ) : ready && canWrite ? (
        <form className="doc-form" onSubmit={(e) => void submit(e)}>
          <ErrorBanner error={action.error} />
          <div className="form-grid">
            <TextField label={t("outputQty")} value={draft.quantity} required max={20} onChange={(quantity) => setDraft((d) => ({ ...d, quantity }))} />
            {lots ? (
              <TextField
                label={t("outputLot")}
                hint={t("outputLotHint", { number: issue.number })}
                code
                max={40}
                value={draft.lot_code}
                onChange={(lot_code) => setDraft((d) => ({ ...d, lot_code }))}
              />
            ) : null}
            <TextField label={ti("made")} type="date" value={draft.manufacture_date} onChange={(manufacture_date) => setDraft((d) => ({ ...d, manufacture_date }))} />
            <TextField
              label={t("expiry")}
              type="date"
              hint={t("outputExpiryHint")}
              value={draft.expiry_date}
              onChange={(expiry_date) => setDraft((d) => ({ ...d, expiry_date }))}
            />
            <StoreSelect
              label={t("store")}
              value={draft.store_id}
              stores={places.stores}
              emptyLabel={t("outputStoreDefault")}
              onChange={(store_id) => setDraft((d) => ({ ...d, store_id }))}
            />
          </div>
          <div className="form-actions">
            <button type="submit" className="button button-primary" disabled={!valid || action.busy === "output"}>
              {t("recordOutput")}
            </button>
          </div>
        </form>
      ) : null}
    </section>
  );
}
