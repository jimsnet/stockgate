"use client";

import { useTranslations } from "next-intl";
import { useMemo, useRef, useState } from "react";
import type { Paged } from "@/lib/api";
import { useFacilityFilter } from "../FacilityScope";
import { useDates, useLoad, useQty } from "../ops/data";
import { SkuLink } from "../ops/StockLinks";
import { Empty, ErrorBanner, Loading } from "../ops/ui";
import { NoMatches, Pager, TableHead, useTableQuery, type HeadColumn } from "../table/DataTable";
import { Sparkline, TrendChart } from "./Charts";
import { defaultRange, RangeTools, rangeQuery, Stat, useFigures, type Range } from "./Tools";
import type { SkuInsightRow, SkuSummary } from "./types";

/** Stock coming in and going out over time, for all SKUs or one, with each SKU's level and rate of use. */
export function SkuInsights() {
  const t = useTranslations("ops.insights");
  const [range, setRange] = useState<Range>(defaultRange);
  const [sku, setSku] = useState<string | null>(null);
  const top = useRef<HTMLElement>(null);
  const facilities = useFacilityFilter();
  const query = { ...rangeQuery(range), facility_id: facilities };
  const all = useLoad<SkuSummary>("inventory/v1/insights/skus/summary", query);
  const one = useLoad<SkuSummary>(sku ? "inventory/v1/insights/skus/summary" : null, { ...query, sku_id: sku ?? undefined });

  const pick = (id: string) => {
    setSku(id);
    top.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  };

  return (
    <section className="resource insights" aria-label={t("skus.title")} ref={top}>
      <p className="field-hint">{t("skus.hint")}</p>
      <RangeTools range={range} onChange={setRange} />
      {all.error ? <ErrorBanner error={all.error} onRetry={all.reload} /> : all.data === null ? <Loading /> : <Overview data={all.data} />}
      {sku ? <OneSku summary={one} onClose={() => setSku(null)} /> : null}
      <Ranking range={range} facilities={facilities} selected={sku} onPick={pick} />
    </section>
  );
}

function Overview({ data }: { data: SkuSummary }) {
  const t = useTranslations("ops.insights");
  const fig = useFigures();
  const { totals } = data;
  const moved = totals.receipts + totals.consumptions + totals.transfers + totals.rejections + totals.adjustments;
  return (
    <>
      <div className="kpi-grid">
        <Stat label={t("skus.inStock")} value={fig.count(totals.skus_in_stock)} />
        <Stat label={t("skus.moved")} value={fig.count(totals.skus_moved)} />
        <Stat label={t("skus.idle")} value={fig.count(totals.idle_skus)} hint={t("skus.idleHint")} tone={totals.idle_skus ? "warning" : undefined} />
        <Stat label={t("skus.pendingQc")} value={fig.count(totals.pending_qc_skus)} />
        <Stat label={t("skus.expiringSoon")} value={fig.count(totals.expiring_soon)} hint={t("skus.stockItems")} tone={totals.expiring_soon ? "warning" : undefined} />
        <Stat label={t("skus.expired")} value={fig.count(totals.expired)} hint={t("skus.stockItems")} tone={totals.expired ? "danger" : undefined} />
      </div>
      {moved === 0 ? (
        <Empty title={t("skus.emptyTitle")} body={t("skus.emptyBody")} />
      ) : (
        <div className="insight-card">
          <h2 className="section-title">{t("skus.trendTitle")}</h2>
          <p className="field-hint">{t("skus.trendHint")}</p>
          <TrendChart
            title={t("skus.trendTitle")}
            periodHeading={t("period")}
            periods={data.trend.map((p) => p.period)}
            bucket={data.bucket}
            stacked
            whole
            format={fig.count}
            series={[
              { key: "receipts", label: t("skus.receipts"), tone: "blue", values: data.trend.map((p) => p.receipts) },
              { key: "consumptions", label: t("skus.consumptions"), tone: "purple", values: data.trend.map((p) => p.consumptions) },
              { key: "transfers", label: t("skus.transfers"), tone: "grey", values: data.trend.map((p) => p.transfers) },
              { key: "rejections", label: t("skus.rejections"), tone: "red", values: data.trend.map((p) => p.rejections) },
              { key: "adjustments", label: t("skus.adjustments"), tone: "amber", values: data.trend.map((p) => p.adjustments) },
            ]}
          />
        </div>
      )}
    </>
  );
}

function OneSku({ summary, onClose }: { summary: ReturnType<typeof useLoad<SkuSummary>>; onClose: () => void }) {
  const t = useTranslations("ops.insights");
  const fig = useFigures();
  const { data, error, reload } = summary;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (data === null || data.sku === null) return <Loading />;
  const { sku } = data;
  const unit = (n: number) => `${fig.number(n)} ${sku.uom}`;
  const n = (v: string | null) => (v === null ? 0 : Number(v));
  return (
    <div className="insight-card">
      <div className="insight-focus">
        <h2 className="section-title">
          {t("skus.oneTitle")} <SkuLink id={sku.sku_id} code={sku.sku_code} /> <span className="cell-meta">{sku.sku_name}</span>
        </h2>
        <button type="button" className="button button-secondary button-small" onClick={onClose}>
          {t("skus.close")}
        </button>
      </div>
      <TrendChart
        title={t("skus.oneTitle")}
        periodHeading={t("period")}
        periods={data.trend.map((p) => p.period)}
        bucket={data.bucket}
        format={unit}
        rightFormat={unit}
        series={[
          { key: "received", label: t("received"), tone: "blue", values: data.trend.map((p) => n(p.received)) },
          { key: "consumed", label: t("consumed"), tone: "purple", values: data.trend.map((p) => n(p.consumed)) },
          { key: "rejected", label: t("rejected"), tone: "red", values: data.trend.map((p) => n(p.rejected)) },
          { key: "on_hand", label: t("onHand"), tone: "green", kind: "line", axis: "right", values: data.trend.map((p) => n(p.on_hand)) },
        ]}
      />
    </div>
  );
}

function Ranking({ range, facilities, selected, onPick }: { range: Range; facilities: string[] | undefined; selected: string | null; onPick: (id: string) => void }) {
  const t = useTranslations("ops.insights");
  const qty = useQty();
  const dates = useDates();
  const fig = useFigures();
  const columns = useMemo<HeadColumn[]>(() => {
    const number = { kind: "number" } as const;
    return [
      { key: "sku", label: t("sku"), sort: true, filter: { kind: "text" } },
      { key: "on_hand", label: t("onHand"), sort: true, filter: number },
      { key: "trend", label: t("trend") },
      { key: "available", label: t("available"), sort: true, filter: number },
      { key: "received", label: t("received"), sort: true, filter: number },
      { key: "consumed", label: t("consumed"), sort: true, filter: number },
      { key: "daily_use", label: t("dailyUse"), sort: true, filter: number },
      { key: "days_of_cover", label: t("daysOfCover"), sort: true, filter: number },
      { key: "rejected", label: t("rejected"), sort: true, filter: number },
      { key: "reject_rate", label: t("rejectRate"), sort: true, filter: number },
      { key: "net_change", label: t("netChange"), sort: true, filter: number },
      { key: "last_movement", label: t("lastMovement"), sort: true, filter: { kind: "date" } },
    ];
  }, [t]);
  const table = useTableQuery({ columns, resetKey: JSON.stringify([range, facilities]) });
  const { data, error, reload } = useLoad<Paged<SkuInsightRow>>("inventory/v1/insights/skus", {
    ...rangeQuery(range),
    facility_id: facilities,
    ...table.params,
  });

  const cell = (row: SkuInsightRow, key: string): React.ReactNode => {
    const unit = (v: string) => `${qty(v)} ${row.uom}`;
    switch (key) {
      case "sku":
        return (
          <>
            <button type="button" className="link-button link code" aria-pressed={selected === row.sku_id} title={t("skus.focus", { code: row.sku_code })} onClick={() => onPick(row.sku_id)}>
              {row.sku_code}
            </button>
            <span className="cell-meta">{row.sku_name}</span>
          </>
        );
      case "trend":
        return <Sparkline values={row.trend.map(Number)} tone="green" />;
      case "on_hand":
      case "available":
      case "received":
      case "consumed":
        return unit(row[key]);
      case "daily_use":
        return `${fig.number(Number(row.daily_use))} ${row.uom}`;
      case "rejected":
        return Number(row.rejected) > 0 ? <span className="text-danger">{unit(row.rejected)}</span> : unit(row.rejected);
      case "reject_rate":
        return fig.percent(row.reject_rate);
      case "net_change": {
        const v = Number(row.net_change);
        return `${v > 0 ? "+" : ""}${unit(row.net_change)}`;
      }
      case "days_of_cover":
        if (row.days_of_cover === null) return <span className="cell-meta">{t("skus.notUsed")}</span>;
        return <span className={row.days_of_cover < 7 ? "badge badge-danger" : row.days_of_cover < 30 ? "badge badge-warning" : undefined}>{t("days", { count: row.days_of_cover })}</span>;
      case "last_movement":
        return dates.date(row.last_movement);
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
          <caption className="section-title">{t("skus.rankingTitle")}</caption>
          <TableHead columns={columns} query={table} />
          <tbody>
            {data.items.length === 0 ? (
              <NoMatches span={columns.length} query={table} />
            ) : (
              data.items.map((row) => (
                <tr key={row.sku_id} className={selected === row.sku_id ? "is-selected" : undefined}>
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
