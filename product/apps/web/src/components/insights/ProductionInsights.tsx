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
import type { ProductInsightRow, ProductionSummary } from "./types";

interface Picked {
  /** null: requests without a recipe product */
  id: string | null;
  code: string | null;
  name: string | null;
}

/** What each product consumed and how much of it was wasted against its recipe, over time. */
export function ProductionInsights() {
  const t = useTranslations("ops.insights");
  const [range, setRange] = useState<Range>(defaultRange);
  const [product, setProduct] = useState<Picked | null>(null);
  const top = useRef<HTMLElement>(null);
  const facilities = useFacilityFilter();
  const summary = useLoad<ProductionSummary>("workflow/v1/insights/production/summary", {
    ...rangeQuery(range),
    facility_id: facilities,
    product_id: product?.id ?? undefined,
    no_product: product !== null && product.id === null ? "true" : undefined,
  });

  const pick = (p: Picked) => {
    setProduct(p);
    top.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  };

  return (
    <section className="resource insights" aria-label={t("production.title")} ref={top}>
      <p className="field-hint">{t("production.hint")}</p>
      <RangeTools range={range} onChange={setRange} />
      {product ? (
        <div className="insight-focus">
          <span>
            {t("showing")} {product.code ? <strong className="code">{product.code}</strong> : <strong>{t("production.noProduct")}</strong>} {product.name ?? ""}
          </span>
          <button type="button" className="button button-secondary button-small" onClick={() => setProduct(null)}>
            {t("production.all")}
          </button>
        </div>
      ) : null}
      {summary.error ? (
        <ErrorBanner error={summary.error} onRetry={summary.reload} />
      ) : summary.data === null ? (
        <Loading />
      ) : (
        <Overview data={summary.data} single={product !== null} />
      )}
      <Ranking range={range} facilities={facilities} selected={product} onPick={pick} />
    </section>
  );
}

function Overview({ data, single }: { data: ProductionSummary; single: boolean }) {
  const t = useTranslations("ops.insights");
  const fig = useFigures();
  const qty = useQty();
  const { totals } = data;
  const above = totals.actual_rate !== null && totals.expected_rate !== null && totals.actual_rate > totals.expected_rate;
  const made = data.product?.uom && data.product.made !== null ? `${qty(data.product.made)} ${data.product.uom}` : null;
  return (
    <>
      <div className="kpi-grid">
        <Stat label={t("production.requests")} value={fig.count(totals.requests)} />
        {single ? null : <Stat label={t("production.products")} value={fig.count(totals.products)} />}
        <Stat label={t("production.materials")} value={fig.count(totals.materials)} />
        {single && data.product?.planned ? (
          <Stat label={t("production.made")} value={made ?? "—"} hint={t("production.plannedOf", { planned: `${qty(data.product.planned)} ${data.product.uom ?? ""}` })} />
        ) : null}
        <Stat label={t("production.recorded")} value={fig.count(totals.recorded)} hint={t("production.recordedOf", { count: totals.lines })} tone={totals.recorded < totals.lines ? "warning" : undefined} />
        <Stat label={t("production.overExpected")} value={fig.count(totals.over_expected)} tone={totals.over_expected ? "danger" : undefined} />
        <Stat label={t("production.expectedRate")} value={fig.percent(totals.expected_rate)} />
        <Stat label={t("production.actualRate")} value={fig.percent(totals.actual_rate)} tone={above ? "danger" : undefined} />
      </div>
      {totals.lines === 0 ? (
        <Empty title={t("production.emptyTitle")} body={t("production.emptyBody")} />
      ) : (
        <div className="insight-grid">
          <div className="insight-card insight-wide">
            <h2 className="section-title">{t("production.trendTitle")}</h2>
            <TrendChart
              title={t("production.trendTitle")}
              periodHeading={t("period")}
              periods={data.trend.map((p) => p.period)}
              bucket={data.bucket}
              whole
              format={fig.count}
              rightFormat={(n) => fig.percent(n)}
              series={[
                { key: "requests", label: t("production.requests"), tone: "blue", values: data.trend.map((p) => p.requests) },
                { key: "over", label: t("production.overExpected"), tone: "red", values: data.trend.map((p) => p.over_expected) },
                { key: "expected", label: t("production.expectedRate"), tone: "grey", kind: "line", axis: "right", values: data.trend.map((p) => p.expected_rate) },
                { key: "actual", label: t("production.actualRate"), tone: "amber", kind: "line", axis: "right", values: data.trend.map((p) => p.actual_rate) },
              ]}
            />
          </div>
          <div className="insight-card">
            <h2 className="section-title">{t("production.overPlanTitle")}</h2>
            <p className="field-hint">{t("production.overPlanHint")}</p>
            {data.over_plan.length === 0 ? (
              <p className="field-hint">{t("production.noneOverPlan")}</p>
            ) : (
              <RankBars
                items={data.over_plan.map((m) => ({ key: m.sku_id, label: m.sku_code, value: m.gap ?? 0 }))}
                format={(n) => t("production.points", { value: fig.number(n) })}
              />
            )}
          </div>
          {data.materials ? <Materials data={data} /> : null}
        </div>
      )}
    </>
  );
}

function Materials({ data }: { data: ProductionSummary }) {
  const t = useTranslations("ops.insights");
  const qty = useQty();
  const fig = useFigures();
  return (
    <div className="insight-card insight-wide">
      <div className="table-scroll">
        <table className="data-table">
          <caption className="section-title">{t("production.materialsTitle")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("production.material")}</th>
              <th scope="col">{t("production.requests")}</th>
              <th scope="col">{t("production.issued")}</th>
              <th scope="col">{t("production.expected")}</th>
              <th scope="col">{t("production.actual")}</th>
              <th scope="col">{t("production.expectedRate")}</th>
              <th scope="col">{t("production.actualRate")}</th>
            </tr>
          </thead>
          <tbody>
            {(data.materials ?? []).map((m) => (
              <tr key={m.sku_id}>
                <td data-label={t("production.material")}>
                  <SkuLink id={m.sku_id} code={m.sku_code} />
                  <span className="cell-meta">{m.sku_name}</span>
                </td>
                <td data-label={t("production.requests")}>{m.requests}</td>
                <td data-label={t("production.issued")}>{`${qty(m.issued)} ${m.uom}`}</td>
                <td data-label={t("production.expected")}>{`${qty(m.expected)} ${m.uom}`}</td>
                <td data-label={t("production.actual")}>
                  {m.actual === null ? <span className="cell-meta">{t("production.notRecorded")}</span> : `${qty(m.actual)} ${m.uom}`}
                </td>
                <td data-label={t("production.expectedRate")}>{fig.percent(m.expected_rate)}</td>
                <td data-label={t("production.actualRate")}>
                  <span className={m.gap !== null && m.gap > 0 ? "text-danger" : undefined}>{fig.percent(m.actual_rate)}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Ranking({ range, facilities, selected, onPick }: { range: Range; facilities: readonly string[] | undefined; selected: Picked | null; onPick: (p: Picked) => void }) {
  const t = useTranslations("ops.insights");
  const dates = useDates();
  const qty = useQty();
  const fig = useFigures();
  const columns = useMemo<HeadColumn[]>(() => {
    const number = { kind: "number" } as const;
    return [
      { key: "product", label: t("production.product"), sort: true, filter: { kind: "text" } },
      { key: "requests", label: t("production.requests"), sort: true, filter: number },
      { key: "trend", label: t("trend") },
      { key: "planned", label: t("production.planned"), sort: true, filter: number },
      { key: "made", label: t("production.made"), sort: true, filter: number },
      { key: "materials", label: t("production.materials"), sort: true, filter: number },
      { key: "recorded", label: t("production.recorded"), sort: true, filter: number },
      { key: "over_expected", label: t("production.overExpected"), sort: true, filter: number },
      { key: "expected_rate", label: t("production.expectedRate"), sort: true, filter: number },
      { key: "actual_rate", label: t("production.actualRate"), sort: true, filter: number },
      { key: "gap", label: t("production.gap"), sort: true, filter: number },
      { key: "last_issued", label: t("production.lastIssued"), sort: true, filter: { kind: "date" } },
    ];
  }, [t]);
  const table = useTableQuery({ columns, resetKey: JSON.stringify([range, facilities]) });
  const { data, error, reload } = useLoad<Paged<ProductInsightRow>>("workflow/v1/insights/production", {
    ...rangeQuery(range),
    facility_id: facilities,
    ...table.params,
  });
  const isSelected = (row: ProductInsightRow) => selected !== null && selected.id === row.product_id;

  const cell = (row: ProductInsightRow, key: string): React.ReactNode => {
    const unit = (v: string | null) => (v === null ? "—" : `${qty(v)} ${row.uom ?? ""}`);
    switch (key) {
      case "product":
        return (
          <>
            <button
              type="button"
              className={`link-button link${row.sku_code ? " code" : ""}`}
              aria-pressed={isSelected(row)}
              title={t("production.focus", { code: row.sku_code ?? t("production.noProduct") })}
              onClick={() => onPick({ id: row.product_id, code: row.sku_code, name: row.sku_name })}
            >
              {row.sku_code ?? t("production.noProduct")}
            </button>
            {row.sku_name ? <span className="cell-meta">{row.sku_name}</span> : null}
          </>
        );
      case "trend":
        return <Sparkline values={row.trend} />;
      case "planned":
        return unit(row.planned);
      case "made":
        return unit(row.made);
      case "recorded":
        return row.recorded < row.lines ? <span className="text-warning">{t("production.recordedShort", { recorded: row.recorded, lines: row.lines })}</span> : t("production.recordedShort", { recorded: row.recorded, lines: row.lines });
      case "over_expected":
        return row.over_expected > 0 ? <span className="text-danger">{row.over_expected}</span> : 0;
      case "expected_rate":
        return fig.percent(row.expected_rate);
      case "actual_rate":
        return fig.percent(row.actual_rate);
      case "gap":
        return row.gap === null ? "—" : <span className={row.gap > 0 ? "badge badge-danger" : "badge badge-ok"}>{t("production.points", { value: `${row.gap > 0 ? "+" : ""}${fig.number(row.gap)}` })}</span>;
      case "last_issued":
        return dates.date(row.last_issued);
      case "requests":
      case "materials":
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
          <caption className="section-title">{t("production.rankingTitle")}</caption>
          <TableHead columns={columns} query={table} />
          <tbody>
            {data.items.length === 0 ? (
              <NoMatches span={columns.length} query={table} />
            ) : (
              data.items.map((row) => (
                <tr key={row.product_id ?? "none"} className={isSelected(row) ? "is-selected" : undefined}>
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
