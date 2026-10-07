"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useState } from "react";
import { api, type Paged } from "@/lib/api";
import { Icon } from "../Icon";
import { IconButton } from "../IconButton";
import { rowOpen } from "../rowOpen";
import { FormDialog, useErrorMessage, type FieldDef, type FormValues, type Mode } from "./FormDialog";

export interface Row {
  id: string;
  version: number;
  status: string;
}

export interface Column<T> {
  key: string;
  label: string;
  render: (row: T) => React.ReactNode;
}

export interface Filter {
  name: string;
  label: string;
  options: { value: string; label: string }[];
}

export interface ResourceText {
  add: string;
  createTitle: string;
  editTitle: string;
  emptyTitle: string;
  emptyBody: string;
  listLabel: string;
}

interface Props<T extends Row> {
  /** service path, e.g. "catalog/v1/stores" */
  resource: string;
  columns: Column<T>[];
  fields: FieldDef[];
  text: ResourceText;
  canWrite: boolean;
  /** form values for a new record */
  blank: FormValues;
  toForm: (row: T) => FormValues;
  filters?: Filter[];
  /** whether a row may be (de)activated from the list (e.g. not the default store) */
  canToggle?: (row: T) => boolean;
  extraActions?: (row: T, run: (body: Record<string, unknown>) => Promise<void>) => React.ReactNode;
  pageSize?: number;
  adjust?: (changed: string, values: FormValues, mode: Mode) => FormValues;
  transform?: (body: Record<string, unknown>, values: FormValues, mode: Mode) => Record<string, unknown>;
  dialogExtra?: (values: FormValues) => React.ReactNode;
}

const DEBOUNCE_MS = 300;

type DialogState = { mode: Mode; row: Row | null; initial: FormValues } | null;

/**
 * List + search + status filter + paging + create/edit dialogs for one catalog resource. Shows a table on wide
 * screens and stacked cards on phones (same markup, see .data-table in src/styles/components.css).
 */
export function ResourceManager<T extends Row>({
  resource,
  columns,
  fields,
  text,
  canWrite,
  blank,
  toForm,
  filters = [],
  canToggle,
  extraActions,
  pageSize = 50,
  adjust,
  transform,
  dialogExtra,
}: Props<T>) {
  const t = useTranslations("catalog.common");
  const message = useErrorMessage();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [filterValues, setFilterValues] = useState<Record<string, string>>({});
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<Paged<T> | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const [reloads, setReloads] = useState(0);
  const [dialog, setDialog] = useState<DialogState>(null);

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(q.trim());
      setOffset(0);
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [q]);

  useEffect(() => {
    const controller = new AbortController();
    setLoadError(null);
    api<Paged<T>>(resource, {
      query: { q: query, status, limit: pageSize, offset, ...filterValues },
      signal: controller.signal,
    })
      .then(setData)
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setLoadError(error);
      });
    return () => controller.abort();
  }, [resource, query, status, offset, filterValues, reloads, pageSize]);

  const reload = useCallback(() => setReloads((n) => n + 1), []);
  const filtered = query !== "" || status !== "" || Object.values(filterValues).some(Boolean);

  async function save(body: Record<string, unknown>) {
    if (!dialog) return;
    if (dialog.mode === "create") {
      await api(resource, { method: "POST", body });
    } else if (dialog.row) {
      await api(`${resource}/${dialog.row.id}`, { method: "PATCH", body, version: dialog.row.version });
    }
    setDialog(null);
    setSaved(true);
    reload();
  }

  async function run(row: Row, body: Record<string, unknown>) {
    setActionError(null);
    setSaved(false);
    try {
      await api(`${resource}/${row.id}`, { method: "PATCH", body, version: row.version });
      setSaved(true);
    } catch (error) {
      setActionError(error);
    }
    reload();
  }

  return (
    <section className="resource" aria-label={text.listLabel}>
      <div className="toolbar">
        <label className="field-inline toolbar-search">
          <span className="visually-hidden">{t("search")}</span>
          <input
            type="search"
            className="input"
            placeholder={t("search")}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
        <label className="field-inline">
          <span className="visually-hidden">{t("status")}</span>
          <select
            className="select"
            aria-label={t("status")}
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">{t("statusAll")}</option>
            <option value="active">{t("active")}</option>
            <option value="inactive">{t("inactive")}</option>
          </select>
        </label>
        {filters.map((filter) => (
          <label key={filter.name} className="field-inline">
            <span className="visually-hidden">{filter.label}</span>
            <select
              className="select"
              aria-label={filter.label}
              value={filterValues[filter.name] ?? ""}
              onChange={(e) => {
                setFilterValues((prev) => ({ ...prev, [filter.name]: e.target.value }));
                setOffset(0);
              }}
            >
              <option value="">{filter.label}</option>
              {filter.options.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </label>
        ))}
        <div className="toolbar-spacer" />
        {canWrite ? (
          <button type="button" className="button button-primary" onClick={() => setDialog({ mode: "create", row: null, initial: blank })}>
            {text.add}
          </button>
        ) : null}
      </div>

      <div aria-live="polite" className="live">
        {saved ? (
          <p className="banner banner-info" role="status">
            {t("saved")}
          </p>
        ) : null}
        {actionError ? (
          <p className="banner banner-danger" role="alert">
            <Icon name="warning" size={20} />
            <span>{message(actionError)}</span>
          </p>
        ) : null}
      </div>

      {loadError ? (
        <div className="banner banner-danger" role="alert">
          <Icon name="warning" size={20} />
          <span>{message(loadError)}</span>
          <button type="button" className="button button-secondary" onClick={reload}>
            {t("retry")}
          </button>
        </div>
      ) : data === null ? (
        <p className="loading" role="status" aria-busy="true">
          {t("loading")}
        </p>
      ) : data.items.length === 0 ? (
        <div className="empty-state">
          <div className="empty-icon">
            <Icon name="empty" size={32} />
          </div>
          <h2 className="empty-title">{filtered ? t("noResults") : text.emptyTitle}</h2>
          <p className="empty-body">{filtered ? t("noResultsBody") : text.emptyBody}</p>
          {canWrite && !filtered ? (
            <button type="button" className="button button-primary" onClick={() => setDialog({ mode: "create", row: null, initial: blank })}>
              {text.add}
            </button>
          ) : null}
        </div>
      ) : (
        <>
          <table className="data-table">
            <thead>
              <tr>
                {columns.map((c) => (
                  <th key={c.key} scope="col">
                    {c.label}
                  </th>
                ))}
                {canWrite ? (
                  <th scope="col">
                    <span className="visually-hidden">{t("actions")}</span>
                  </th>
                ) : null}
              </tr>
            </thead>
            <tbody>
              {data.items.map((row) => (
                <tr
                  key={row.id}
                  data-inactive={row.status !== "active" || undefined}
                  {...(canWrite ? rowOpen(() => setDialog({ mode: "edit", row, initial: toForm(row) })) : {})}
                >
                  {columns.map((c) => (
                    <td key={c.key} data-label={c.label}>
                      {c.render(row)}
                    </td>
                  ))}
                  {canWrite ? (
                    <td className="row-actions">
                      <IconButton icon="edit" label={t("edit")} onClick={() => setDialog({ mode: "edit", row, initial: toForm(row) })} />
                      {extraActions?.(row, (body) => run(row, body))}
                      {!canToggle || canToggle(row) ? (
                        <IconButton
                          icon={row.status === "active" ? "deactivate" : "activate"}
                          label={row.status === "active" ? t("deactivate") : t("activate")}
                          onClick={() => void run(row, { status: row.status === "active" ? "inactive" : "active" })}
                        />
                      ) : null}
                    </td>
                  ) : null}
                </tr>
              ))}
            </tbody>
          </table>
          <Pager total={data.total} offset={offset} size={pageSize} onChange={setOffset} />
        </>
      )}

      {canWrite ? (
        <FormDialog
          open={dialog !== null}
          title={dialog?.mode === "edit" ? text.editTitle : text.createTitle}
          mode={dialog?.mode ?? "create"}
          fields={fields}
          initial={dialog?.initial ?? blank}
          onSubmit={save}
          onClose={() => setDialog(null)}
          adjust={adjust}
          transform={transform}
          extra={dialogExtra}
        />
      ) : null}
    </section>
  );
}

function Pager({ total, offset, size, onChange }: { total: number; offset: number; size: number; onChange: (n: number) => void }) {
  const t = useTranslations("catalog.common");
  if (total <= size) return null;
  return (
    <nav className="pager" aria-label={t("pages")}>
      <button type="button" className="button button-secondary" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - size))}>
        {t("previous")}
      </button>
      <span>{t("pageInfo", { from: offset + 1, to: Math.min(offset + size, total), total })}</span>
      <button type="button" className="button button-secondary" disabled={offset + size >= total} onClick={() => onChange(offset + size)}>
        {t("next")}
      </button>
    </nav>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const t = useTranslations("catalog.common");
  return <span className={`badge badge-${status === "active" ? "ok" : "muted"}`}>{status === "active" ? t("active") : t("inactive")}</span>;
}
