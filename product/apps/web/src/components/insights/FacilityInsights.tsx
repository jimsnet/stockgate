"use client";

import { useTranslations } from "next-intl";
import { useMemo, useRef, useState } from "react";
import type { Paged } from "@/lib/api";
import { useFacilityFilter } from "../FacilityScope";
import { useDates, useLoad } from "../ops/data";
import { Empty, ErrorBanner, Loading } from "../ops/ui";
import { NoMatches, Pager, TableHead, useTableQuery, type HeadColumn } from "../table/DataTable";
import { Sparkline, TrendChart, type Tone } from "./Charts";
import { defaultRange, RangeTools, rangeQuery, Stat, useFigures, type Range } from "./Tools";
import type { FacilityInsightRow, FacilityRef, FacilitySummary } from "./types";

const TONES: Tone[] = ["blue", "purple", "green", "amber", "grey", "red"];

/** What each facility holds and how busy it is, one level of the facility tree at a time. */
export function FacilityInsights() {
  const t = useTranslations("ops.insights");
  const [range, setRange] = useState<Range>(defaultRange);
  const [focus, setFocus] = useState<FacilityRef | null>(null);
  const top = useRef<HTMLElement>(null);
  const facilities = useFacilityFilter();
  const summary = useLoad<FacilitySummary>("inventory/v1/insights/facilities/summary", {
    ...rangeQuery(range),
    facility_id: facilities,
    focus_id: focus?.facility_id,
  });

  const go = (f: FacilityRef | null) => {
    setFocus(f);
    top.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  };

  return (
    <section className="resource insights" aria-label={t("facilities.title")} ref={top}>
      <p className="field-hint">{t("facilities.hint")}</p>
      <RangeTools range={range} onChange={setRange} />
      {focus ? <Trail focus={focus} trail={summary.data?.focus?.facility_id === focus.facility_id ? summary.data.trail : []} onGo={go} /> : null}
      {summary.error ? (
        <ErrorBanner error={summary.error} onRetry={summary.reload} />
      ) : summary.data === null ? (
        <Loading />
      ) : (
        <Overview data={summary.data} />
      )}
      <Ranking range={range} facilities={facilities} parent={focus} onPick={go} />
    </section>
  );
}

function Trail({ focus, trail, onGo }: { focus: FacilityRef; trail: FacilityRef[]; onGo: (f: FacilityRef | null) => void }) {
  const t = useTranslations("ops.insights");
  return (
    <nav className="insight-focus" aria-label={t("facilities.trail")}>
      <ol className="insight-trail">
        <li>
          <button type="button" className="link-button link" onClick={() => onGo(null)}>
            {t("facilities.all")}
          </button>
        </li>
        {trail.map((f) => (
          <li key={f.facility_id}>
            <button type="button" className="link-button link code" onClick={() => onGo(f)}>
              {f.code}
            </button>
          </li>
        ))}
        <li aria-current="location">
          <strong className="code">{focus.code}</strong> {focus.name}
        </li>
      </ol>
    </nav>
  );
}

function Overview({ data }: { data: FacilitySummary }) {
  const t = useTranslations("ops.insights");
  const fig = useFigures();
  const { totals } = data;
  const periods = data.trend.map((p) => p.period);
  return (
    <>
      <div className="kpi-grid">
        <Stat label={t("facilities.skus")} value={fig.count(totals.skus)} />
        <Stat label={t("facilities.items")} value={fig.count(totals.items)} hint={t("facilities.itemsHint")} />
        <Stat label={t("facilities.pending")} value={fig.count(totals.pending_items)} />
        <Stat label={t("facilities.failed")} value={fig.count(totals.failed_items)} tone={totals.failed_items ? "warning" : undefined} />
        <Stat label={t("skus.expiringSoon")} value={fig.count(totals.expiring_soon)} tone={totals.expiring_soon ? "warning" : undefined} />
        <Stat label={t("skus.expired")} value={fig.count(totals.expired)} tone={totals.expired ? "danger" : undefined} />
        <Stat label={t("facilities.movements")} value={fig.count(totals.movements)} />
      </div>
      {totals.movements === 0 ? (
        <Empty title={t("facilities.emptyTitle")} body={t("facilities.emptyBody")} />
      ) : (
        <div className="insight-grid">
          <div className="insight-card insight-wide">
            <h2 className="section-title">{t("facilities.trendTitle")}</h2>
            <TrendChart
              title={t("facilities.trendTitle")}
              periodHeading={t("period")}
              periods={periods}
              bucket={data.bucket}
              stacked
              whole
              format={fig.count}
              series={[
                { key: "receipts", label: t("skus.receipts"), tone: "blue", values: data.trend.map((p) => p.receipts) },
                { key: "consumptions", label: t("skus.consumptions"), tone: "purple", values: data.trend.map((p) => p.consumptions) },
                { key: "in", label: t("facilities.transfersIn"), tone: "green", values: data.trend.map((p) => p.transfers_in) },
                { key: "out", label: t("facilities.transfersOut"), tone: "grey", values: data.trend.map((p) => p.transfers_out) },
                { key: "rejections", label: t("skus.rejections"), tone: "red", values: data.trend.map((p) => p.rejections) },
                { key: "adjustments", label: t("skus.adjustments"), tone: "amber", values: data.trend.map((p) => p.adjustments) },
              ]}
            />
          </div>
          {data.busiest.length > 1 ? (
            <div className="insight-card insight-wide">
              <h2 className="section-title">{t("facilities.busiestTitle")}</h2>
              <p className="field-hint">{t("facilities.busiestHint")}</p>
              <TrendChart
                title={t("facilities.busiestTitle")}
                periodHeading={t("period")}
                periods={periods}
                bucket={data.bucket}
                stacked
                whole
                format={fig.count}
                series={data.busiest.map((f, i) => ({ key: f.facility_id, label: f.code, tone: TONES[i % TONES.length] ?? "grey", values: f.movements }))}
              />
            </div>
          ) : null}
        </div>
      )}
    </>
  );
}

function Ranking({ range, facilities, parent, onPick }: { range: Range; facilities: readonly string[] | undefined; parent: FacilityRef | null; onPick: (f: FacilityRef) => void }) {
  const t = useTranslations("ops.insights");
  const types = useTranslations("catalog.facilities.types");
  const dates = useDates();
  const fig = useFigures();
  const columns = useMemo<HeadColumn[]>(() => {
    const number = { kind: "number" } as const;
    return [
      { key: "facility", label: t("facilities.facility"), sort: true, filter: { kind: "text" } },
      { key: "movements", label: t("facilities.movements"), sort: true, filter: number },
      { key: "share", label: t("facilities.share"), sort: true, filter: number },
      { key: "trend", label: t("trend") },
      { key: "receipts", label: t("skus.receipts"), sort: true, filter: number },
      { key: "consumptions", label: t("skus.consumptions"), sort: true, filter: number },
      { key: "transfers_in", label: t("facilities.transfersIn"), sort: true, filter: number },
      { key: "transfers_out", label: t("facilities.transfersOut"), sort: true, filter: number },
      { key: "rejections", label: t("skus.rejections"), sort: true, filter: number },
      { key: "skus", label: t("facilities.skus"), sort: true, filter: number },
      { key: "items", label: t("facilities.items"), sort: true, filter: number },
      { key: "pending_items", label: t("facilities.pending"), sort: true, filter: number },
      { key: "expiring_soon", label: t("skus.expiringSoon"), sort: true, filter: number },
      { key: "last_movement", label: t("lastMovement"), sort: true, filter: { kind: "date" } },
    ];
  }, [t]);
  const table = useTableQuery({ columns, resetKey: JSON.stringify([range, facilities, parent?.facility_id]) });
  const { data, error, reload } = useLoad<Paged<FacilityInsightRow>>("inventory/v1/insights/facilities", {
    ...rangeQuery(range),
    facility_id: facilities,
    parent_id: parent?.facility_id,
    ...table.params,
  });

  const cell = (row: FacilityInsightRow, key: string): React.ReactNode => {
    switch (key) {
      case "facility":
        return (
          <>
            <button type="button" className="link-button link code" title={t("facilities.focus", { code: row.code })} onClick={() => onPick(row)}>
              {row.code}
            </button>
            <span className="cell-meta">
              {row.name} · {types.has(row.type) ? types(row.type) : row.type}
              {row.children > 0 ? ` · ${t("facilities.children", { count: row.children })}` : ""}
            </span>
          </>
        );
      case "share":
        return fig.percent(row.share);
      case "trend":
        return <Sparkline values={row.trend} />;
      case "rejections":
        return row.rejections > 0 ? <span className="text-danger">{row.rejections}</span> : 0;
      case "pending_items":
        return row.pending_items > 0 ? <span className="badge badge-warning">{row.pending_items}</span> : 0;
      case "expiring_soon":
        return row.expiring_soon > 0 ? <span className="badge badge-warning">{row.expiring_soon}</span> : 0;
      case "last_movement":
        return row.last_movement ? dates.date(row.last_movement) : "—";
      case "movements":
      case "receipts":
      case "consumptions":
      case "transfers_in":
      case "transfers_out":
      case "skus":
      case "items":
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
          <caption className="section-title">{parent ? t("facilities.inside", { code: parent.code }) : t("facilities.rankingTitle")}</caption>
          <TableHead columns={columns} query={table} />
          <tbody>
            {data.items.length === 0 ? (
              <NoMatches span={columns.length} query={table} />
            ) : (
              data.items.map((row) => (
                <tr key={row.facility_id}>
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
