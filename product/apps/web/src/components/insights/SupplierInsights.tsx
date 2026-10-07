"use client";

import { useTranslations } from "next-intl";
import { useMemo, useRef, useState } from "react";
import type { Paged } from "@/lib/api";
import { useFacilityFilter } from "../FacilityScope";
import { useDates, useLoad, useQty } from "../ops/data";
import { SkuLink } from "../ops/StockLinks";
import { Empty, ErrorBanner, Loading } from "../ops/ui";
import { NoMatches, Pager, TableHead, useTableQuery, type HeadColumn } from "../table/DataTable";
import { RankBars, Sparkline, TrendChart } from "./Charts";
import { defaultRange, RangeTools, rangeQuery, Stat, useFigures, type Range } from "./Tools";
import type { SupplierInsightRow, SupplierSummary } from "./types";

interface Picked {
  id: string;
  code: string;
  name: string;
}

/** Deliveries per supplier over time and the quality of what they brought. */
export function SupplierInsights() {
  const t = useTranslations("ops.insights");
  const [range, setRange] = useState<Range>(defaultRange);
  const [supplier, setSupplier] = useState<Picked | null>(null);
  const top = useRef<HTMLElement>(null);
  const facilities = useFacilityFilter();
  const query = { ...rangeQuery(range), facility_id: facilities };
  const summary = useLoad<SupplierSummary>("workflow/v1/insights/suppliers/summary", { ...query, supplier_id: supplier?.id });

  const pick = (p: Picked) => {
    setSupplier(p);
    top.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  };

  return (
    <section className="resource insights" aria-label={t("suppliers.title")} ref={top}>
      <p className="field-hint">{t("suppliers.hint")}</p>
      <RangeTools range={range} onChange={setRange} />
      {supplier ? (
        <div className="insight-focus">
          <span>
            {t("showing")} <strong className="code">{supplier.code}</strong> {supplier.name}
          </span>
          <button type="button" className="button button-secondary button-small" onClick={() => setSupplier(null)}>
            {t("suppliers.all")}
          </button>
        </div>
      ) : null}
      {summary.error ? (
        <ErrorBanner error={summary.error} onRetry={summary.reload} />
      ) : summary.data === null ? (
        <Loading />
      ) : (
        <Overview data={summary.data} single={supplier !== null} />
      )}
      <Ranking range={range} facilities={facilities} selected={supplier?.id ?? null} onPick={pick} />
    </section>
  );
}

function Overview({ data, single }: { data: SupplierSummary; single: boolean }) {
  const t = useTranslations("ops.insights");
  const tr = useTranslations("ops.qc.reasons");
  const fig = useFigures();
  const { totals } = data;
  const periods = data.trend.map((p) => p.period);
  const passTone = totals.pass_rate !== null && totals.pass_rate < 90 ? "danger" : totals.pass_rate !== null && totals.pass_rate < 98 ? "warning" : undefined;
  const reason = (code: string | null) => (code && tr.has(code) ? tr(code) : (code ?? t("suppliers.noReason")));
  return (
    <>
      <div className="kpi-grid">
        {single ? null : <Stat label={t("suppliers.suppliers")} value={fig.count(totals.suppliers)} />}
        <Stat label={t("suppliers.receipts")} value={fig.count(totals.receipts)} />
        <Stat label={t("suppliers.lines")} value={fig.count(totals.lines)} />
        <Stat label={t("suppliers.skus")} value={fig.count(totals.skus)} />
        <Stat label={t("suppliers.inspected")} value={fig.count(totals.inspected)} hint={t("suppliers.rejectedOf", { count: totals.rejected })} />
        <Stat label={t("suppliers.passRate")} value={fig.percent(totals.pass_rate)} tone={passTone} />
      </div>
      {totals.receipts === 0 ? (
        <Empty title={t("suppliers.emptyTitle")} body={t("suppliers.emptyBody")} />
      ) : (
        <div className="insight-grid">
          <div className="insight-card insight-wide">
            <h2 className="section-title">{t("suppliers.trendTitle")}</h2>
            <TrendChart
              title={t("suppliers.trendTitle")}
              periodHeading={t("period")}
              periods={periods}
              bucket={data.bucket}
              whole
              format={fig.count}
              rightFormat={(n) => fig.percent(n)}
              rightTop={100}
              series={[
                { key: "receipts", label: t("suppliers.receipts"), tone: "blue", values: data.trend.map((p) => p.receipts) },
                { key: "rejected", label: t("suppliers.rejectedLines"), tone: "red", values: data.trend.map((p) => p.rejected) },
                { key: "pass", label: t("suppliers.passRate"), tone: "green", kind: "line", axis: "right", values: data.trend.map((p) => p.pass_rate) },
              ]}
            />
          </div>
          <div className="insight-card">
            <h2 className="section-title">{t("suppliers.reasonsTitle")}</h2>
            {data.reasons.length === 0 ? (
              <p className="field-hint">{t("suppliers.noRejections")}</p>
            ) : (
              <RankBars items={data.reasons.map((r) => ({ key: r.reason_code ?? "", label: reason(r.reason_code), value: r.lines }))} format={fig.count} />
            )}
          </div>
          {data.skus ? <SupplierSkus data={data} /> : null}
        </div>
      )}
    </>
  );
}

function SupplierSkus({ data }: { data: SupplierSummary }) {
  const t = useTranslations("ops.insights");
  const qty = useQty();
  const dates = useDates();
  const fig = useFigures();
  return (
    <div className="insight-card insight-wide">
      <div className="table-scroll">
        <table className="data-table">
          <caption className="section-title">{t("suppliers.skusTitle")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("sku")}</th>
              <th scope="col">{t("suppliers.receipts")}</th>
              <th scope="col">{t("received")}</th>
              <th scope="col">{t("suppliers.inspectedQty")}</th>
              <th scope="col">{t("rejected")}</th>
              <th scope="col">{t("rejectRate")}</th>
              <th scope="col">{t("suppliers.lastReceived")}</th>
            </tr>
          </thead>
          <tbody>
            {(data.skus ?? []).map((s) => (
              <tr key={s.sku_id}>
                <td data-label={t("sku")}>
                  <SkuLink id={s.sku_id} code={s.sku_code} />
                  <span className="cell-meta">{s.sku_name}</span>
                </td>
                <td data-label={t("suppliers.receipts")}>{s.receipts}</td>
                <td data-label={t("received")}>{`${qty(s.received)} ${s.uom}`}</td>
                <td data-label={t("suppliers.inspectedQty")}>{`${qty(s.inspected)} ${s.uom}`}</td>
                <td data-label={t("rejected")}>{Number(s.failed) > 0 ? <span className="text-danger">{`${qty(s.failed)} ${s.uom}`}</span> : `0 ${s.uom}`}</td>
                <td data-label={t("rejectRate")}>{fig.percent(s.reject_rate)}</td>
                <td data-label={t("suppliers.lastReceived")}>{dates.date(s.last_received)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Ranking({ range, facilities, selected, onPick }: { range: Range; facilities: readonly string[] | undefined; selected: string | null; onPick: (p: Picked) => void }) {
  const t = useTranslations("ops.insights");
  const dates = useDates();
  const fig = useFigures();
  const columns = useMemo<HeadColumn[]>(() => {
    const number = { kind: "number" } as const;
    return [
      { key: "supplier", label: t("suppliers.supplier"), sort: true, filter: { kind: "text" } },
      { key: "receipts", label: t("suppliers.receipts"), sort: true, filter: number },
      { key: "share", label: t("suppliers.share"), sort: true, filter: number },
      { key: "trend", label: t("trend") },
      { key: "lines", label: t("suppliers.lines"), sort: true, filter: number },
      { key: "skus", label: t("suppliers.skus"), sort: true, filter: number },
      { key: "inspected", label: t("suppliers.inspected"), sort: true, filter: number },
      { key: "rejected", label: t("suppliers.rejectedLines"), sort: true, filter: number },
      { key: "pass_rate", label: t("suppliers.passRate"), sort: true, filter: number },
      { key: "delivery_days", label: t("suppliers.deliveryDays"), sort: true, filter: number },
      { key: "last_received", label: t("suppliers.lastReceived"), sort: true, filter: { kind: "date" } },
    ];
  }, [t]);
  const table = useTableQuery({ columns, resetKey: JSON.stringify([range, facilities]) });
  const { data, error, reload } = useLoad<Paged<SupplierInsightRow>>("workflow/v1/insights/suppliers", {
    ...rangeQuery(range),
    facility_id: facilities,
    ...table.params,
  });

  const cell = (row: SupplierInsightRow, key: string): React.ReactNode => {
    switch (key) {
      case "supplier":
        return (
          <>
            <button
              type="button"
              className="link-button link code"
              aria-pressed={selected === row.supplier_id}
              title={t("suppliers.focus", { code: row.code })}
              onClick={() => onPick({ id: row.supplier_id, code: row.code, name: row.name })}
            >
              {row.code}
            </button>
            <span className="cell-meta">{row.name}</span>
          </>
        );
      case "share":
        return fig.percent(row.share);
      case "trend":
        return <Sparkline values={row.trend} />;
      case "rejected":
        return row.rejected > 0 ? <span className="text-danger">{row.rejected}</span> : 0;
      case "pass_rate":
        return row.pass_rate === null ? <span className="cell-meta">{t("suppliers.notInspected")}</span> : <span className={row.pass_rate < 90 ? "text-danger" : undefined}>{fig.percent(row.pass_rate)}</span>;
      case "delivery_days":
        return row.delivery_days === null ? "—" : t("days", { count: row.delivery_days });
      case "last_received":
        return dates.date(row.last_received);
      case "receipts":
      case "lines":
      case "skus":
      case "inspected":
        return row[key];
      default:
        return null;
    }
  };

  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (data === null) return null;
  if (data.total === 0 && !table.filtered) return null;
  return (
    <div className="insight-card">
      <div className="table-scroll">
        <table className="data-table">
          <caption className="section-title">{t("suppliers.rankingTitle")}</caption>
          <TableHead columns={columns} query={table} />
          <tbody>
            {data.items.length === 0 ? (
              <NoMatches span={columns.length} query={table} />
            ) : (
              data.items.map((row) => (
                <tr key={row.supplier_id} className={selected === row.supplier_id ? "is-selected" : undefined}>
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
    </div>
  );
}
