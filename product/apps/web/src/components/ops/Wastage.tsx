"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { useId, useMemo, useState } from "react";
import type { Paged } from "@/lib/api";
import { useFacilityFilter } from "../FacilityScope";
import { NoMatches, Pager, TableHead, useTableQuery, type HeadColumn } from "../table/DataTable";
import { useDates, useLoad, useQty } from "./data";
import { SkuLink } from "./StockLinks";
import type { WastageRow } from "./types";
import { Empty, ErrorBanner, Loading } from "./ui";

const GROUPS = ["material", "product", "line"] as const;
type Group = (typeof GROUPS)[number];

const daysAgo = (n: number) => new Date(Date.now() - n * 86_400_000).toISOString().slice(0, 10);

/** Expected (recipe) against actual (recorded) wastage of issued materials, by material, product or line. */
export function WastageReport() {
  const t = useTranslations("ops.wastage");
  const [group, setGroup] = useState<Group>("material");
  const [from, setFrom] = useState(daysAgo(30));
  const [to, setTo] = useState("");
  const ids = { from: useId(), to: useId() };
  return (
    <section className="resource" aria-label={t("title")}>
      <p className="field-hint">{t("hint")}</p>
      <div className="report-tools">
        <div className="field">
          <span className="field-label">{t("groupBy")}</span>
          <div className="segmented" role="radiogroup" aria-label={t("groupBy")}>
            {GROUPS.map((g) => (
              <button
                key={g}
                type="button"
                role="radio"
                aria-checked={group === g}
                className={`button button-small ${group === g ? "button-primary" : "button-secondary"}`}
                onClick={() => setGroup(g)}
              >
                {t(`groups.${g}`)}
              </button>
            ))}
          </div>
        </div>
        <div className="field">
          <label htmlFor={ids.from} className="field-label">
            {t("from")}
          </label>
          <input id={ids.from} type="date" className="input" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={ids.to} className="field-label">
            {t("to")}
          </label>
          <input id={ids.to} type="date" className="input" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} />
        </div>
      </div>
      <ReportTable key={group} group={group} from={from} to={to} />
    </section>
  );
}

function ReportTable({ group, from, to }: { group: Group; from: string; to: string }) {
  const t = useTranslations("ops.wastage");
  const qty = useQty();
  const dates = useDates();
  const facilities = useFacilityFilter();

  const columns = useMemo<HeadColumn[]>(() => {
    const number = { kind: "number" } as const;
    const figures: HeadColumn[] = [
      { key: "issued", label: t("issued"), sort: true, filter: number },
      { key: "expected", label: t("expected"), sort: true, filter: number },
      { key: "actual", label: t("actual"), sort: true, filter: number },
      { key: "variance", label: t("variance"), sort: true, filter: number },
      { key: "expected_rate", label: t("expectedRate"), sort: true, filter: number },
      { key: "rate", label: t("rate"), sort: true, filter: number },
    ];
    const material: HeadColumn = { key: "material", label: t("material"), sort: true, filter: { kind: "text" } };
    if (group === "line")
      return [
        { key: "number", label: t("request"), sort: true, filter: { kind: "text" } },
        { key: "issued_at", label: t("issuedAt"), sort: true, filter: { kind: "date" } },
        { key: "product", label: t("product"), sort: true, filter: { kind: "text" } },
        material,
        ...figures,
        { key: "notes", label: t("notes"), sort: true, filter: { kind: "text" } },
      ];
    return [
      ...(group === "product" ? [{ key: "product", label: t("product"), sort: true, filter: { kind: "text" } } as HeadColumn] : []),
      material,
      ...figures,
      { key: "requests", label: t("requests"), sort: true, filter: number },
      { key: "unrecorded", label: t("unrecorded"), sort: true, filter: number },
    ];
  }, [group, t]);

  const table = useTableQuery({ columns, resetKey: JSON.stringify([from, to, facilities]) });
  const { data, error, reload } = useLoad<Paged<WastageRow>>("workflow/v1/reports/wastage", {
    group,
    from: from || undefined,
    to: to || undefined,
    facility_id: facilities,
    ...table.params,
  });

  const percent = (n: number | null) => (n === null ? "—" : `${n.toLocaleString(undefined, { maximumFractionDigits: 2 })}%`);
  const cell = (row: WastageRow, key: string): React.ReactNode => {
    switch (key) {
      case "number":
        return row.issue_id ? (
          <Link href={`/app/consumption/${row.issue_id}`} className="link code">
            {row.number}
          </Link>
        ) : null;
      case "issued_at":
        return dates.date(row.issued_at);
      case "product":
        return row.product_sku_id && row.product ? <SkuLink id={row.product_sku_id} code={row.product} /> : <span className="cell-meta">{t("noProduct")}</span>;
      case "material":
        return (
          <>
            <SkuLink id={row.material_sku_id} code={row.material} />
            <span className="cell-meta">{row.material_name}</span>
          </>
        );
      case "issued":
      case "expected":
        return `${qty(row[key])} ${row.uom}`;
      case "actual":
        return row.actual === null ? <span className="badge badge-warning">{t("notRecorded")}</span> : `${qty(row.actual)} ${row.uom}`;
      case "variance": {
        if (row.variance === null) return "—";
        const v = Number(row.variance);
        return (
          <span className={v > 0 ? "text-danger" : v < 0 ? "text-ok" : undefined}>
            {v > 0 ? "+" : ""}
            {qty(row.variance)} {row.uom}
          </span>
        );
      }
      case "expected_rate":
        return percent(row.expected_rate);
      case "rate":
        return percent(row.rate);
      case "requests":
        return row.requests;
      case "unrecorded":
        return row.unrecorded > 0 ? <span className="badge badge-warning">{row.unrecorded}</span> : 0;
      case "notes":
        return row.notes ?? "—";
      default:
        return null;
    }
  };

  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (data === null) return <Loading />;
  if (data.total === 0 && !table.filtered) return <Empty title={t("emptyTitle")} body={t("emptyBody")} />;
  return (
    <>
      <div className="table-scroll">
        <table className="data-table">
          <caption className="visually-hidden">{t("title")}</caption>
          <TableHead columns={columns} query={table} />
          <tbody>
            {data.items.length === 0 ? (
              <NoMatches span={columns.length} query={table} />
            ) : (
              data.items.map((row) => (
                <tr key={`${row.issue_id ?? ""}-${row.line_no ?? ""}-${row.product_sku_id ?? ""}-${row.material_sku_id}`}>
                  {columns.map((c) => (
                    <td key={c.key} data-label={c.label}>
                      {cell(row, c.key)}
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
  );
}
