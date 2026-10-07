"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import type { Paged } from "@/lib/api";
import { useFacilityFilter } from "../FacilityScope";
import { useRowHref } from "../rowOpen";
import { useLoad } from "./data";
import { Empty, ErrorBanner, Loading, Pager } from "./ui";

export interface Column<T> {
  key: string;
  label: string;
  render: (row: T) => React.ReactNode;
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

/** Newest-first list of workflow documents: number search, status filter, paging; cards on phones. */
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
  const t = useTranslations("catalog.common");
  const ts = useTranslations("ops.status");
  const rowHref = useRowHref();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState(initialStatus);
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(q.trim());
      setOffset(0);
    }, 300);
    return () => clearTimeout(timer);
  }, [q]);

  const facilities = useFacilityFilter();
  useEffect(() => setOffset(0), [facilities]);
  const { data, error, reload } = useLoad<Paged<T>>(resource, { ...extra, q: query, status, facility_id: facilities, limit: pageSize, offset });
  const filtered = query !== "" || status !== initialStatus || Object.values(extra ?? {}).some(Boolean);

  return (
    <section className="resource" aria-label={label}>
      <div className="toolbar">
        <label className="field-inline toolbar-search">
          <span className="visually-hidden">{searchLabel}</span>
          <input type="search" className="input" placeholder={searchLabel} value={q} onChange={(e) => setQ(e.target.value)} />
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
            {statuses.map((s) => (
              <option key={s} value={s}>
                {ts.has(s as never) ? ts(s as never) : s}
              </option>
            ))}
          </select>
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
      ) : data.items.length === 0 ? (
        <Empty title={filtered ? t("noResults") : empty.title} body={filtered ? t("noResultsBody") : empty.body}>
          {create && !filtered ? (
            <Link href={create.href} className="button button-primary">
              {create.label}
            </Link>
          ) : null}
        </Empty>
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
              </tr>
            </thead>
            <tbody>
              {data.items.map((row) => (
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
              ))}
            </tbody>
          </table>
          <Pager total={data.total} offset={offset} size={pageSize} onChange={setOffset} />
        </>
      )}
    </section>
  );
}
