"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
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
 * Column headers with a sort button and a filter button that opens the column's filter in a pop-up. Active
 * filters show as removable chips under the headers. On phones (cards, no header row) one button opens every
 * filter and a sort choice as a panel.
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
  const hasTools = sortable.length > 0 || columns.some((c) => c.filter);
  const active = columns.filter((c) => c.filter && (query.inputs[c.key] ?? "").trim() !== "");
  const [panel, setPanel] = useState(false);
  const sortId = useId();
  const panelId = useId();
  const span = columns.length + (lead !== undefined ? 1 : 0) + (trail !== undefined ? 1 : 0);
  return (
    <thead className={hasTools ? "table-head has-tools" : "table-head"}>
      <tr className="head-row">
        {lead !== undefined ? <th scope="col">{lead}</th> : null}
        {columns.map((c) => {
          const state = query.sort === c.key ? "ascending" : query.sort === `-${c.key}` ? "descending" : undefined;
          return (
            <th key={c.key} scope="col" aria-sort={state}>
              <span className="th-tools">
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
                {c.filter ? <FilterPopover column={c} filter={c.filter} query={query} /> : null}
              </span>
            </th>
          );
        })}
        {trail !== undefined ? <th scope="col">{trail}</th> : null}
      </tr>
      {hasTools ? (
        <tr className={`table-tools${active.length > 0 ? " is-filtered" : ""}`}>
          <td colSpan={span}>
            <div className="table-tools-bar">
              <button
                type="button"
                className="button button-secondary button-small tools-toggle"
                aria-expanded={panel}
                aria-controls={panelId}
                onClick={() => setPanel((p) => !p)}
              >
                <Icon name="filter" size={16} />
                {t("filterAndSort")}
                {active.length > 0 ? <span className="count-pill">{active.length}</span> : null}
              </button>
              {active.map((c) => (
                <span key={c.key} className="filter-chip">
                  <span>
                    {c.label}: <strong>{shown(c, query.inputs[c.key] ?? "")}</strong>
                  </span>
                  <button type="button" className="chip-remove" aria-label={t("removeFilter", { column: c.label })} onClick={() => query.setFilter(c.key, "")}>
                    <Icon name="close" size={14} />
                  </button>
                </span>
              ))}
              {active.length > 1 ? (
                <button type="button" className="button button-secondary button-small" onClick={query.clear}>
                  {t("clearFilters")}
                </button>
              ) : null}
            </div>
            {panel ? (
              <div id={panelId} className="tools-panel">
                {columns
                  .filter((c) => c.filter)
                  .map((c) => (
                    <div key={c.key} className="field">
                      <span className="field-label">{c.label}</span>
                      <FilterInput column={c} filter={c.filter!} query={query} />
                    </div>
                  ))}
                {sortable.length > 0 ? (
                  <label className="field" htmlFor={sortId}>
                    <span className="field-label">{t("sort")}</span>
                    <select id={sortId} className="select filter-input" value={query.sort} onChange={(e) => query.setSort(e.target.value)}>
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
              </div>
            ) : null}
          </td>
        </tr>
      ) : null}
    </thead>
  );
}

/** A filter's value as people read it: the option's name, or a date range. */
function shown(column: HeadColumn, value: string): string {
  const filter = column.filter;
  if (filter?.kind === "select") return filter.options.find((o) => o.value === value)?.label ?? value;
  if (filter?.kind === "date" && value.includes("..")) {
    const [from = "", to = ""] = value.split("..");
    return from === to ? from : `${from || "…"} – ${to || "…"}`;
  }
  return value.trim();
}

/** The funnel button in a column header and the pop-up it opens (in the top layer, so no scroll box clips it). */
function FilterPopover({ column, filter, query }: { column: HeadColumn; filter: ColumnFilter; query: TableQuery }) {
  const t = useTranslations("table");
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const on = (query.inputs[column.key] ?? "").trim() !== "";

  const place = useCallback(() => {
    const b = button.current?.getBoundingClientRect();
    const p = pop.current;
    if (!b || !p) return;
    const width = p.offsetWidth;
    const start = document.dir === "rtl" ? b.right - width : b.left;
    p.style.top = `${Math.round(b.bottom + 4)}px`;
    p.style.left = `${Math.round(Math.min(Math.max(8, start), window.innerWidth - width - 8))}px`;
  }, []);

  useEffect(() => {
    if (!open) return;
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [open, place]);

  const hide = () => pop.current?.hidePopover?.();
  return (
    <>
      <button
        ref={button}
        type="button"
        className={`filter-button${on ? " is-active" : ""}`}
        popoverTarget={id}
        aria-label={t("filterBy", { column: column.label })}
        title={t("filterBy", { column: column.label })}
        aria-expanded={open}
      >
        <Icon name="filter" size={14} />
      </button>
      <div
        ref={pop}
        id={id}
        popover="auto"
        className="filter-pop"
        onToggle={(e) => {
          const isOpen = (e.nativeEvent as ToggleEvent).newState === "open";
          setOpen(isOpen);
          if (!isOpen) return;
          place();
          pop.current?.querySelector<HTMLElement>("input, select")?.focus();
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !(e.target instanceof HTMLButtonElement)) {
            e.preventDefault();
            hide();
          }
        }}
      >
        <span className="field-label">{t("filterBy", { column: column.label })}</span>
        <FilterInput column={column} filter={filter} query={query} />
        {filter.kind === "number" ? <span className="field-hint">{t("numberHint")}</span> : null}
        <span className="filter-pop-actions">
          <button type="button" className="button button-secondary button-small" disabled={!on} onClick={() => query.setFilter(column.key, "")}>
            {t("clear")}
          </button>
          <button type="button" className="button button-primary button-small" onClick={hide}>
            {t("done")}
          </button>
        </span>
      </div>
    </>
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
