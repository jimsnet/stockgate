"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { Icon } from "../Icon";

export type ColumnFilter =
  | { kind: "text" }
  | { kind: "number" }
  | { kind: "date" }
  | { kind: "select"; options: { value: string; label: string }[] };

/** A table column as the header sees it. `key` is the service's column name for sort and filter. */
export interface HeadColumn {
  key: string;
  label: string;
  sort?: boolean;
  filter?: ColumnFilter;
}

export const PAGE_SIZES = [20, 50, 100] as const;
const DEBOUNCE_MS = 300;
const NUMBER = /^(<=|>=|<|>|=)?\s*-?\d{1,12}(\.\d{1,6})?$/;

function valid(filter: ColumnFilter | undefined, value: string): boolean {
  if (!value.trim()) return true;
  return filter?.kind !== "number" || NUMBER.test(value.trim());
}

/**
 * Sort, per-column filters and paging for a server-side list. `params` goes straight into the request
 * (`sort`, repeated `filter=column:value`, `limit`, `offset`); typing is debounced, invalid numbers are held back.
 */
export function useTableQuery({
  columns,
  initialFilters = {},
  pageSize = 50,
  resetKey = "",
}: {
  columns: HeadColumn[];
  initialFilters?: Record<string, string>;
  pageSize?: number;
  /** anything else that narrows the list; a change goes back to the first page */
  resetKey?: string;
}) {
  const [sort, setSortState] = useState("");
  const [inputs, setInputs] = useState<Record<string, string>>(initialFilters);
  const [applied, setApplied] = useState<Record<string, string>>(initialFilters);
  const [offset, setOffset] = useState(0);
  const [size, setSizeState] = useState(pageSize);

  useEffect(() => {
    const timer = setTimeout(() => {
      setApplied((current) => (JSON.stringify(current) === JSON.stringify(inputs) ? current : inputs));
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [inputs]);
  const filterKey = JSON.stringify(applied);
  useEffect(() => setOffset(0), [filterKey, resetKey, sort, size]);

  const byKey = useMemo(() => new Map(columns.map((c) => [c.key, c.filter])), [columns]);
  const filter = Object.entries(applied)
    .filter(([key, value]) => value.trim() !== "" && byKey.has(key) && valid(byKey.get(key), value))
    .map(([key, value]) => `${key}:${value.trim()}`);
  /** none → ascending → descending → none */
  const toggleSort = useCallback((key: string) => setSortState((s) => (s === key ? `-${key}` : s === `-${key}` ? "" : key)), []);
  const setFilter = useCallback(
    (key: string, value: string) => setInputs((f) => ((f[key] ?? "") === value ? f : { ...f, [key]: value })),
    [],
  );
  const clear = useCallback(() => {
    setInputs({});
    setApplied({});
  }, []);

  return {
    sort,
    toggleSort,
    setSort: setSortState,
    inputs,
    setFilter,
    invalid: (key: string) => !valid(byKey.get(key), inputs[key] ?? ""),
    clear,
    filtered: filter.length > 0,
    offset,
    setOffset,
    size,
    setSize: setSizeState,
    params: { sort: sort || undefined, filter, limit: size, offset },
  };
}

export type TableQuery = ReturnType<typeof useTableQuery>;

/**
 * Column headers with sort buttons, and a filter row under them. On phones (cards, no header row) the filters
 * and a sort choice stay reachable as a stacked panel.
 */
export function TableHead({
  columns,
  query,
  lead,
  trail,
}: {
  columns: HeadColumn[];
  query: TableQuery;
  /** an extra first cell (e.g. a select-all column) */
  lead?: React.ReactNode;
  /** an extra last cell (e.g. row actions) */
  trail?: React.ReactNode;
}) {
  const t = useTranslations("table");
  const sortable = columns.filter((c) => c.sort);
  const hasFilters = columns.some((c) => c.filter);
  const sortId = useId();
  return (
    <thead className={hasFilters || sortable.length > 0 ? "table-head has-tools" : "table-head"}>
      <tr className="head-row">
        {lead !== undefined ? <th scope="col">{lead}</th> : null}
        {columns.map((c) => {
          const state = query.sort === c.key ? "ascending" : query.sort === `-${c.key}` ? "descending" : undefined;
          return (
            <th key={c.key} scope="col" aria-sort={state}>
              {c.sort ? (
                <button type="button" className="sort-button" onClick={() => query.toggleSort(c.key)} aria-label={t("sortBy", { column: c.label })}>
                  <span>{c.label}</span>
                  <span className={`sort-icon${state ? " is-active" : ""}`} aria-hidden="true">
                    <Icon name={state === "descending" ? "sort-desc" : state === "ascending" ? "sort-asc" : "sort"} size={16} />
                  </span>
                </button>
              ) : (
                c.label
              )}
            </th>
          );
        })}
        {trail !== undefined ? <th scope="col">{trail}</th> : null}
      </tr>
      {hasFilters || sortable.length > 0 ? (
        <tr className="filter-row">
          {lead !== undefined ? <td className="filter-spacer" /> : null}
          {columns.map((c) => (
            <td key={c.key} data-label={c.label}>
              {c.filter ? <FilterInput column={c} filter={c.filter} query={query} /> : null}
            </td>
          ))}
          {trail !== undefined || sortable.length > 0 ? (
            <td className="filter-tools">
              {sortable.length > 0 ? (
                <label className="sort-mobile" htmlFor={sortId}>
                  <span>{t("sort")}</span>
                  <select id={sortId} className="select" value={query.sort} onChange={(e) => query.setSort(e.target.value)}>
                    <option value="">{t("defaultOrder")}</option>
                    {sortable.flatMap((c) => [
                      <option key={c.key} value={c.key}>
                        {t("ascendingBy", { column: c.label })}
                      </option>,
                      <option key={`-${c.key}`} value={`-${c.key}`}>
                        {t("descendingBy", { column: c.label })}
                      </option>,
                    ])}
                  </select>
                </label>
              ) : null}
              {query.filtered ? (
                <button type="button" className="button button-secondary button-small" onClick={query.clear}>
                  {t("clearFilters")}
                </button>
              ) : null}
            </td>
          ) : null}
        </tr>
      ) : null}
    </thead>
  );
}

function FilterInput({ column, filter, query }: { column: HeadColumn; filter: ColumnFilter; query: TableQuery }) {
  const t = useTranslations("table");
  const value = query.inputs[column.key] ?? "";
  const label = t("filterBy", { column: column.label });
  if (filter.kind === "select") {
    return (
      <select className="select filter-input" aria-label={label} value={value} onChange={(e) => query.setFilter(column.key, e.target.value)}>
        <option value="">{t("any")}</option>
        {filter.options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    );
  }
  if (filter.kind === "date") {
    const [from = "", to = ""] = value.includes("..") ? value.split("..") : [value, value];
    const set = (a: string, b: string) => query.setFilter(column.key, a || b ? `${a}..${b}` : "");
    return (
      <span className="filter-dates">
        <input type="date" className="input filter-input" aria-label={`${label}: ${t("from")}`} title={t("from")} value={from} max={to || undefined} onChange={(e) => set(e.target.value, to)} />
        <input type="date" className="input filter-input" aria-label={`${label}: ${t("to")}`} title={t("to")} value={to} min={from || undefined} onChange={(e) => set(from, e.target.value)} />
      </span>
    );
  }
  const invalid = query.invalid(column.key);
  return (
    <input
      type="search"
      className="input filter-input"
      aria-label={label}
      aria-invalid={invalid || undefined}
      title={filter.kind === "number" ? t("numberHint") : undefined}
      placeholder={filter.kind === "number" ? t("numberPlaceholder") : t("textPlaceholder")}
      inputMode={filter.kind === "number" ? "decimal" : undefined}
      value={value}
      onChange={(e) => query.setFilter(column.key, e.target.value)}
    />
  );
}

/** The single row shown when filters leave nothing. */
export function NoMatches({ span, query }: { span: number; query: TableQuery }) {
  const t = useTranslations("table");
  return (
    <tr className="no-matches">
      <td colSpan={span}>
        <span>{t("noMatches")}</span>
        {query.filtered ? (
          <button type="button" className="button button-secondary button-small" onClick={query.clear}>
            {t("clearFilters")}
          </button>
        ) : null}
      </td>
    </tr>
  );
}

/** Paging: first, previous, next, last, "1–50 of 230" and the page size. */
export function Pager({
  total,
  offset,
  size,
  onChange,
  onSize,
}: {
  total: number;
  offset: number;
  size: number;
  onChange: (offset: number) => void;
  onSize?: (size: number) => void;
}) {
  const t = useTranslations("table");
  const sizeId = useId();
  const smallest = onSize ? Math.min(...PAGE_SIZES, size) : size;
  if (total <= smallest) return null;
  const last = Math.max(0, Math.floor((total - 1) / size) * size);
  return (
    <nav className="pager" aria-label={t("pages")}>
      {onSize ? (
        <label className="pager-size" htmlFor={sizeId}>
          <span>{t("pageSize")}</span>
          <select id={sizeId} className="select" value={size} onChange={(e) => onSize(Number(e.target.value))}>
            {[...new Set([...PAGE_SIZES, size])]
              .sort((a, b) => a - b)
              .map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
          </select>
        </label>
      ) : null}
      <span className="pager-info">{t("pageInfo", { from: Math.min(offset + 1, total), to: Math.min(offset + size, total), total })}</span>
      <span className="pager-buttons">
        <PageButton icon="first" label={t("first")} disabled={offset === 0} onClick={() => onChange(0)} />
        <PageButton icon="previous" label={t("previous")} disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - size))} />
        <PageButton icon="next" label={t("next")} disabled={offset + size >= total} onClick={() => onChange(offset + size)} />
        <PageButton icon="last" label={t("last")} disabled={offset >= last} onClick={() => onChange(last)} />
      </span>
    </nav>
  );
}

function PageButton({ icon, label, disabled, onClick }: { icon: string; label: string; disabled: boolean; onClick: () => void }) {
  return (
    <button type="button" className="button button-secondary pager-button" aria-label={label} title={label} disabled={disabled} onClick={onClick}>
      <Icon name={`page-${icon}`} size={18} />
    </button>
  );
}
