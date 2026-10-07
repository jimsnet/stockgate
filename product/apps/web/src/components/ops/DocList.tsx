"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { useEffect, useMemo, useState } from "react";
import type { Paged } from "@/lib/api";
import { useFacilityFilter } from "../FacilityScope";
import { useRowHref } from "../rowOpen";
import { NoMatches, Pager, TableHead, useTableQuery, type ColumnFilter, type HeadColumn } from "../table/DataTable";
import { useLoad } from "./data";
import { Empty, ErrorBanner, Loading } from "./ui";

export interface Column<T> {
  /** also the service's column name for sorting and filtering */
  key: string;
  label: string;
  render: (row: T) => React.ReactNode;
  /** how the column is filtered; text by default, `false` for none */
  filter?: ColumnFilter | false;
  sort?: false;
}

interface Props<T> {
  /** service path, e.g. "workflow/v1/receipts" */
  resource: string;
  label: string;
  statuses: string[];
  initialStatus?: string;
  columns: Column<T>[];
  href: (row: T) => string;
  number: (row: T) => string;
  searchLabel: string;
  empty: { title: string; body: string };
  create?: { href: string; label: string };
  pageSize?: number;
  /** more filters for the service, e.g. a scanned code */
  query?: Record<string, string>;
}

/** Workflow documents: search, sortable and filterable columns, paging; cards on phones. */
export function DocList<T extends { id: string }>({
  resource,
  label,
  statuses,
  initialStatus = "",
  columns,
  href,
  number,
  searchLabel,
  empty,
  create,
  pageSize = 50,
  query: extra,
}: Props<T>) {
  const ts = useTranslations("ops.status");
  const rowHref = useRowHref();
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => setSearch(q.trim()), 300);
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
                ? { kind: "select", options: statuses.map((s) => ({ value: s, label: ts.has(s as never) ? ts(s as never) : s })) }
                : { kind: "text" })),
      })),
    [columns, statuses, ts],
  );
  const facilities = useFacilityFilter();
  const table = useTableQuery({
    columns: head,
    initialFilters: initialStatus ? { status: initialStatus } : {},
    pageSize,
    resetKey: JSON.stringify([search, facilities, extra]),
  });
  const { data, error, reload } = useLoad<Paged<T>>(resource, { ...extra, q: search, facility_id: facilities, ...table.params });
  const narrowed = search !== "" || table.filtered || Object.values(extra ?? {}).some(Boolean);

  return (
    <section className="resource" aria-label={label}>
      <div className="toolbar">
        <label className="field-inline toolbar-search">
          <span className="visually-hidden">{searchLabel}</span>
          <input type="search" className="input" placeholder={searchLabel} value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <div className="toolbar-spacer" />
        {create ? (
          <Link href={create.href} className="button button-primary">
            {create.label}
          </Link>
        ) : null}
      </div>

      {error ? (
        <ErrorBanner error={error} onRetry={reload} />
      ) : data === null ? (
        <Loading />
      ) : data.total === 0 && !narrowed ? (
        <Empty title={empty.title} body={empty.body}>
          {create ? (
            <Link href={create.href} className="button button-primary">
              {create.label}
            </Link>
          ) : null}
        </Empty>
      ) : (
        <>
          <div className="table-scroll">
          <table className="data-table">
            <caption className="visually-hidden">{label}</caption>
            <TableHead columns={head} query={table} />
            <tbody>
              {data.items.length === 0 ? (
                <NoMatches span={columns.length} query={table} />
              ) : (
                data.items.map((row) => (
                  <tr key={row.id} {...rowHref(href(row))}>
                    {columns.map((c, n) => (
                      <td key={c.key} data-label={c.label}>
                        {n === 0 ? (
                          <Link href={href(row)} className="link code">
                            {number(row)}
                          </Link>
                        ) : (
                          c.render(row)
                        )}
                      </td>
                    ))}
                  </tr>
                ))
              )}
            </tbody>
          </table>
          </div>
          <Pager total={data.total} offset={table.offset} size={table.size} onChange={table.setOffset} onSize={table.setSize} />
        </>
      )}
    </section>
  );
}
