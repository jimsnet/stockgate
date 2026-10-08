"use client";

import { useTranslations } from "next-intl";
import { useCallback, useMemo, useRef, useState } from "react";
import type { Paged } from "@/lib/api";
import { useFacilityFilter } from "../FacilityScope";
import { useDates, useLoad } from "../ops/data";
import { Empty, ErrorBanner, Loading } from "../ops/ui";
import { NoMatches, Pager, TableHead, useTableQuery, type HeadColumn } from "../table/DataTable";
import { RankBars, Sparkline, TrendChart } from "./Charts";
import { defaultRange, RangeTools, rangeQuery, Stat, useFigures, type Range } from "./Tools";
import type { InspectorInsightRow, InspectorSummary } from "./types";

interface Picked {
  id: string;
  name: string | null;
}

/** A person's name, or a short form of their id when no name is known yet. */
function useWho() {
  const t = useTranslations("ops.insights");
  return useCallback((id: string, name: string | null) => name ?? t("inspectors.unnamed", { id: id.slice(0, 8) }), [t]);
}

/** Waiting time: hours up to two days, then days. */
function useWait() {
  const t = useTranslations("ops.insights");
  const fig = useFigures();
  return useCallback(
    (hours: number | null) => (hours === null ? "—" : hours < 48 ? t("inspectors.hours", { value: fig.number(hours) }) : t("days", { count: Math.round(hours / 2.4) / 10 })),
    [fig, t],
  );
}

/** Who decides on stock waiting for QC, how much they reject and how long stock waits for them. */
export function InspectorInsights() {
  const t = useTranslations("ops.insights");
  const who = useWho();
  const [range, setRange] = useState<Range>(defaultRange);
  const [person, setPerson] = useState<Picked | null>(null);
  const top = useRef<HTMLElement>(null);
  const facilities = useFacilityFilter();
  const summary = useLoad<InspectorSummary>("workflow/v1/insights/inspectors/summary", {
    ...rangeQuery(range),
    facility_id: facilities,
    user_id: person?.id,
  });

  const pick = (p: Picked) => {
    setPerson(p);
    top.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  };

  return (
    <section className="resource insights" aria-label={t("inspectors.title")} ref={top}>
      <p className="field-hint">{t("inspectors.hint")}</p>
      <RangeTools range={range} onChange={setRange} />
      {person ? (
        <div className="insight-focus">
          <span>
            {t("showing")} <strong>{who(person.id, person.name)}</strong>
          </span>
          <button type="button" className="button button-secondary button-small" onClick={() => setPerson(null)}>
            {t("inspectors.all")}
          </button>
        </div>
      ) : null}
      {summary.error ? (
        <ErrorBanner error={summary.error} onRetry={summary.reload} />
      ) : summary.data === null ? (
        <Loading />
      ) : (
        <Overview data={summary.data} single={person !== null} />
      )}
      <Ranking range={range} facilities={facilities} selected={person?.id ?? null} onPick={pick} />
    </section>
  );
}

function Overview({ data, single }: { data: InspectorSummary; single: boolean }) {
  const t = useTranslations("ops.insights");
  const via = useTranslations("ops.qc.viaKinds");
  const reasons = useTranslations("ops.qc.reasons");
  const fig = useFigures();
  const wait = useWait();
  const { totals } = data;
  const label = (tr: typeof via, key: string | null, fallback: string) => (key && tr.has(key) ? tr(key) : (key ?? fallback));
  const oldest = totals.oldest_open_hours;
  return (
    <>
      <div className="kpi-grid">
        <Stat label={t("inspectors.decisions")} value={fig.count(totals.decisions)} hint={single ? undefined : t("inspectors.byPeople", { count: totals.inspectors })} />
        <Stat label={t("inspectors.rejects")} value={fig.count(totals.rejects)} hint={fig.percent(totals.reject_rate)} />
        <Stat label={t("inspectors.corrections")} value={fig.count(totals.corrections)} tone={totals.corrections ? "warning" : undefined} />
        <Stat label={t("inspectors.scanned")} value={fig.percent(totals.scanned)} />
        <Stat label={t("inspectors.wait")} value={wait(totals.wait_hours)} hint={t("inspectors.waitHint")} />
        <Stat label={t("inspectors.completed")} value={fig.count(totals.completed)} />
        {single ? null : (
          <>
            <Stat label={t("inspectors.openNow")} value={fig.count(totals.open_now)} hint={t("inspectors.waitingItems", { count: totals.waiting_items })} tone={totals.open_now ? "warning" : undefined} />
            <Stat label={t("inspectors.oldest")} value={wait(oldest)} tone={oldest !== null && oldest > 48 ? "danger" : oldest !== null && oldest > 24 ? "warning" : undefined} />
          </>
        )}
      </div>
      {totals.decisions === 0 ? (
        <Empty title={t("inspectors.emptyTitle")} body={t("inspectors.emptyBody")} />
      ) : (
        <div className="insight-grid">
          <div className="insight-card insight-wide">
            <h2 className="section-title">{t("inspectors.trendTitle")}</h2>
            <TrendChart
              title={t("inspectors.trendTitle")}
              periodHeading={t("period")}
              periods={data.trend.map((p) => p.period)}
              bucket={data.bucket}
              whole
              format={fig.count}
              rightFormat={(n) => wait(n)}
              series={[
                { key: "decisions", label: t("inspectors.decisions"), tone: "blue", values: data.trend.map((p) => p.decisions) },
                { key: "rejects", label: t("inspectors.rejects"), tone: "red", values: data.trend.map((p) => p.rejects) },
                { key: "corrections", label: t("inspectors.corrections"), tone: "amber", values: data.trend.map((p) => p.corrections) },
                { key: "wait", label: t("inspectors.wait"), tone: "green", kind: "line", axis: "right", values: data.trend.map((p) => p.wait_hours) },
              ]}
            />
          </div>
          <div className="insight-card">
            <h2 className="section-title">{t("inspectors.channelsTitle")}</h2>
            <RankBars items={data.channels.map((c) => ({ key: c.key ?? "", label: label(via, c.key, "—"), value: c.decisions }))} format={fig.count} />
          </div>
          <div className="insight-card">
            <h2 className="section-title">{t("suppliers.reasonsTitle")}</h2>
            {data.reasons.length === 0 ? (
              <p className="field-hint">{t("suppliers.noRejections")}</p>
            ) : (
              <RankBars items={data.reasons.map((r) => ({ key: r.key ?? "", label: label(reasons, r.key, t("suppliers.noReason")), value: r.decisions }))} format={fig.count} />
            )}
          </div>
        </div>
      )}
    </>
  );
}

function Ranking({ range, facilities, selected, onPick }: { range: Range; facilities: readonly string[] | undefined; selected: string | null; onPick: (p: Picked) => void }) {
  const t = useTranslations("ops.insights");
  const dates = useDates();
  const fig = useFigures();
  const who = useWho();
  const wait = useWait();
  const columns = useMemo<HeadColumn[]>(() => {
    const number = { kind: "number" } as const;
    return [
      { key: "inspector", label: t("inspectors.inspector"), sort: true, filter: { kind: "text" } },
      { key: "decisions", label: t("inspectors.decisions"), sort: true, filter: number },
      { key: "trend", label: t("trend") },
      { key: "rejects", label: t("inspectors.rejects"), sort: true, filter: number },
      { key: "reject_rate", label: t("inspectors.rejectRate"), sort: true, filter: number },
      { key: "corrections", label: t("inspectors.corrections"), sort: true, filter: number },
      { key: "scanned", label: t("inspectors.scanned"), sort: true, filter: number },
      { key: "wait_hours", label: t("inspectors.wait"), sort: true, filter: number },
      { key: "inspections", label: t("inspectors.inspections"), sort: true, filter: number },
      { key: "active_days", label: t("inspectors.activeDays"), sort: true, filter: number },
      { key: "last_decision", label: t("inspectors.lastDecision"), sort: true, filter: { kind: "date" } },
    ];
  }, [t]);
  const table = useTableQuery({ columns, resetKey: JSON.stringify([range, facilities]) });
  const { data, error, reload } = useLoad<Paged<InspectorInsightRow>>("workflow/v1/insights/inspectors", {
    ...rangeQuery(range),
    facility_id: facilities,
    ...table.params,
  });

  const cell = (row: InspectorInsightRow, key: string): React.ReactNode => {
    switch (key) {
      case "inspector":
        return (
          <button
            type="button"
            className="link-button link"
            aria-pressed={selected === row.user_id}
            title={t("inspectors.focus", { name: who(row.user_id, row.name) })}
            onClick={() => onPick({ id: row.user_id, name: row.name })}
          >
            {who(row.user_id, row.name)}
          </button>
        );
      case "trend":
        return <Sparkline values={row.trend} />;
      case "rejects":
        return row.rejects > 0 ? <span className="text-danger">{row.rejects}</span> : 0;
      case "reject_rate":
        return fig.percent(row.reject_rate);
      case "corrections":
        return row.corrections > 0 ? <span className="text-warning">{row.corrections}</span> : 0;
      case "scanned":
        return fig.percent(row.scanned);
      case "wait_hours":
        return wait(row.wait_hours);
      case "last_decision":
        return dates.date(row.last_decision);
      case "decisions":
      case "inspections":
      case "active_days":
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
          <caption className="section-title">{t("inspectors.rankingTitle")}</caption>
          <TableHead columns={columns} query={table} />
          <tbody>
            {data.items.length === 0 ? (
              <NoMatches span={columns.length} query={table} />
            ) : (
              data.items.map((row) => (
                <tr key={row.user_id} className={selected === row.user_id ? "is-selected" : undefined}>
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
