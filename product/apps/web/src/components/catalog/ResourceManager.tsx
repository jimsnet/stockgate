"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type Paged } from "@/lib/api";
import { Icon } from "../Icon";
import { IconButton } from "../IconButton";
import { rowOpen } from "../rowOpen";
import { StatusIcon } from "../StatusIcon";
import { NoMatches, Pager, TableHead, useTableQuery, type ColumnFilter, type HeadColumn } from "../table/DataTable";
import { FormDialog, useErrorMessage, type FieldDef, type FormValues, type Mode } from "./FormDialog";

export interface Row {
  id: string;
  version: number;
  status: string;
}

export interface Column<T> {
  /** also the service's column name for sorting and filtering */
  key: string;
  label: string;
  render: (row: T) => React.ReactNode;
  /** how the column is filtered; text by default, `false` for none */
  filter?: ColumnFilter | false;
  sort?: false;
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
 * List + search + sortable, filterable columns + paging + create/edit dialogs for one catalog resource. Shows a
 * table on wide screens and stacked cards on phones (same markup, see .data-table in src/styles/components.css).
 */
export function ResourceManager<T extends Row>({
  resource,
  columns,
  fields,
  text,
  canWrite,
  blank,
  toForm,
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
  const [data, setData] = useState<Paged<T> | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const [reloads, setReloads] = useState(0);
  const [dialog, setDialog] = useState<DialogState>(null);

  useEffect(() => {
    const timer = setTimeout(() => setQuery(q.trim()), DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [q]);

  const head = useMemo<HeadColumn[]>(
    () =>
      columns.map((c) => ({
        key: c.key,
        label: c.label,
        sort: c.sort !== false,
        filter:
          c.filter === false
            ? undefined
            : (c.filter ??
              (c.key === "status"
                ? {
                    kind: "select",
                    options: [
                      { value: "active", label: t("active") },
                      { value: "inactive", label: t("inactive") },
                    ],
                  }
                : { kind: "text" })),
      })),
    [columns, t],
  );
  const table = useTableQuery({ columns: head, pageSize, resetKey: query });
  const requestKey = JSON.stringify({ q: query, ...table.params });

  useEffect(() => {
    const controller = new AbortController();
    setLoadError(null);
    api<Paged<T>>(resource, {
      query: JSON.parse(requestKey) as Record<string, string>,
      signal: controller.signal,
    })
      .then(setData)
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setLoadError(error);
      });
    return () => controller.abort();
  }, [resource, requestKey, reloads]);

  const reload = useCallback(() => setReloads((n) => n + 1), []);
  const filtered = query !== "" || table.filtered;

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
      ) : data.total === 0 && !filtered ? (
        <div className="empty-state">
          <div className="empty-icon">
            <Icon name="empty" size={32} />
          </div>
          <h2 className="empty-title">{text.emptyTitle}</h2>
          <p className="empty-body">{text.emptyBody}</p>
          {canWrite ? (
            <button type="button" className="button button-primary" onClick={() => setDialog({ mode: "create", row: null, initial: blank })}>
              {text.add}
            </button>
          ) : null}
        </div>
      ) : (
        <>
          <div className="table-scroll">
          <table className="data-table">
            <caption className="visually-hidden">{text.listLabel}</caption>
            <TableHead columns={head} query={table} trail={canWrite ? <span className="visually-hidden">{t("actions")}</span> : undefined} />
            <tbody>
              {data.items.length === 0 ? <NoMatches span={columns.length + (canWrite ? 1 : 0)} query={table} /> : null}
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
          </div>
          <Pager total={data.total} offset={table.offset} size={table.size} onChange={table.setOffset} onSize={table.setSize} />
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

/** A yes/no column's filter (the service compares "true"/"false"). */
export function yesNoFilter(yes: string, no: string): ColumnFilter {
  return {
    kind: "select",
    options: [
      { value: "true", label: yes },
      { value: "false", label: no },
    ],
  };
}

/** Active or inactive, as an icon with the word on hover. */
export function StatusBadge({ status }: { status: string }) {
  const t = useTranslations("catalog.common");
  return <StatusIcon status={status} label={status === "active" ? t("active") : t("inactive")} />;
}
