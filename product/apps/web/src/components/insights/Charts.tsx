"use client";

import { useFormatter } from "next-intl";
import { useCallback } from "react";
import type { Bucket } from "./types";

export type Tone = "blue" | "green" | "amber" | "red" | "grey" | "purple";

export interface Series {
  key: string;
  label: string;
  values: (number | null)[];
  tone: Tone;
  /** bars by default; a line skips periods without a value */
  kind?: "bar" | "line";
  /** the right axis has its own scale (rates, levels) */
  axis?: "left" | "right";
}

const W = 720;
const H = 240;
const TICKS = 4;
const MAX_LABELS = 8;

/** A round top for the axis and its step, e.g. 7 → 8 (step 2); counts keep whole steps. */
export function niceScale(max: number, whole = false): { top: number; step: number } {
  if (!(max > 0)) return { top: whole ? TICKS : 1, step: whole ? 1 : 0.25 };
  const raw = max / TICKS;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  let step = [1, 2, 2.5, 5, 10].map((m) => m * magnitude).find((s) => s >= raw) ?? raw;
  if (whole) step = Math.max(1, Math.ceil(step));
  return { top: step * TICKS, step };
}

/** Period starts ("2026-10-05") as short labels: day and week starts as "5 Oct", months as "Oct 2026". */
export function usePeriodLabel(bucket: Bucket) {
  const format = useFormatter();
  return useCallback(
    (period: string) =>
      format.dateTime(
        new Date(`${period}T00:00:00Z`),
        bucket === "month" ? { month: "short", year: "numeric", timeZone: "UTC" } : { day: "numeric", month: "short", timeZone: "UTC" },
      ),
    [bucket, format],
  );
}

/**
 * Bars (grouped or stacked) and lines over periods, drawn as SVG. Each period's values show on hover and in
 * a table for screen readers.
 */
export function TrendChart({
  title,
  periodHeading,
  periods,
  bucket,
  series,
  stacked = false,
  whole = false,
  format,
  rightFormat,
  rightTop,
}: {
  title: string;
  /** heading of the period column in the screen-reader table */
  periodHeading: string;
  periods: string[];
  bucket: Bucket;
  series: Series[];
  stacked?: boolean;
  /** the left axis counts things (whole steps) */
  whole?: boolean;
  format: (n: number) => string;
  rightFormat?: (n: number) => string;
  /** fixed top of the right axis (100 for percentages) */
  rightTop?: number;
}) {
  const label = usePeriodLabel(bucket);
  const bars = series.filter((s) => (s.kind ?? "bar") === "bar");
  const right = series.filter((s) => s.axis === "right");
  const left = series.filter((s) => s.axis !== "right");
  const pad = { top: 12, right: right.length ? 56 : 12, bottom: 28, left: 56 };
  const inner = { w: W - pad.left - pad.right, h: H - pad.top - pad.bottom };
  const n = Math.max(periods.length, 1);
  const band = inner.w / n;

  const leftValues = periods.map((_, i) =>
    stacked ? bars.filter((s) => s.axis !== "right").reduce((sum, s) => sum + (s.values[i] ?? 0), 0) : Math.max(0, ...left.map((s) => s.values[i] ?? 0)),
  );
  const leftScale = niceScale(Math.max(0, ...leftValues, ...left.filter((s) => s.kind === "line").flatMap((s) => s.values.map((v) => v ?? 0))), whole);
  const rightScale = rightTop
    ? { top: rightTop, step: rightTop / TICKS }
    : niceScale(Math.max(0, ...right.flatMap((s) => s.values.map((v) => v ?? 0))));
  const y = (value: number, axis: "left" | "right" = "left") => {
    const top = axis === "right" ? rightScale.top : leftScale.top;
    return pad.top + inner.h - (Math.max(0, value) / top) * inner.h;
  };
  const x = (i: number) => pad.left + band * i;
  const every = Math.ceil(n / MAX_LABELS);
  const barSeries = bars.filter((s) => s.axis !== "right");
  const groupWidth = band * 0.72;
  const barWidth = stacked ? groupWidth : groupWidth / Math.max(barSeries.length, 1);
  const show = (s: Series, value: number | null) => (value === null ? "—" : s.axis === "right" && rightFormat ? rightFormat(value) : format(value));

  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title} className="chart-svg">
        {Array.from({ length: TICKS + 1 }, (_, k) => {
          const ty = pad.top + inner.h - (inner.h * k) / TICKS;
          return (
            <g key={k} className="chart-grid">
              <line x1={pad.left} x2={W - pad.right} y1={ty} y2={ty} />
              <text x={pad.left - 6} y={ty} textAnchor="end" dominantBaseline="middle">
                {format(leftScale.step * k)}
              </text>
              {right.length ? (
                <text x={W - pad.right + 6} y={ty} dominantBaseline="middle">
                  {(rightFormat ?? format)(rightScale.step * k)}
                </text>
              ) : null}
            </g>
          );
        })}
        {periods.map((period, i) => {
          let base = 0;
          return (
            <g key={period}>
              {barSeries.map((s, j) => {
                const value = s.values[i] ?? 0;
                if (value <= 0) return null;
                const bx = x(i) + (band - groupWidth) / 2 + (stacked ? 0 : j * barWidth);
                const top = y(stacked ? base + value : value);
                const bottom = y(stacked ? base : 0);
                if (stacked) base += value;
                return <rect key={s.key} className={`chart-bar tone-${s.tone}`} x={bx} y={top} width={Math.max(barWidth - 1, 1)} height={Math.max(bottom - top, 1)} rx={2} />;
              })}
              {i % every === 0 ? (
                <text className="chart-label" x={x(i) + band / 2} y={H - 8} textAnchor="middle">
                  {label(period)}
                </text>
              ) : null}
            </g>
          );
        })}
        {series
          .filter((s) => s.kind === "line")
          .map((s) => {
            const axis = s.axis ?? "left";
            const runs: string[][] = [[]];
            s.values.forEach((v, i) => {
              if (v === null) runs.push([]);
              else runs.at(-1)!.push(`${x(i) + band / 2},${y(v, axis)}`);
            });
            return (
              <g key={s.key} className={`chart-line tone-${s.tone}`}>
                {runs.filter((r) => r.length > 1).map((r) => (
                  <polyline key={r[0]} points={r.join(" ")} />
                ))}
                {s.values.map((v, i) => (v === null ? null : <circle key={i} cx={x(i) + band / 2} cy={y(v, axis)} r={3.5} />))}
              </g>
            );
          })}
        {periods.map((period, i) => (
          <rect key={period} className="chart-hit" x={x(i)} y={pad.top} width={band} height={inner.h}>
            <title>{[label(period), ...series.map((s) => `${s.label}: ${show(s, s.values[i] ?? null)}`)].join("\n")}</title>
          </rect>
        ))}
      </svg>
      <figcaption>
        <ul className="chart-legend">
          {series.map((s) => (
            <li key={s.key}>
              <span className={`chart-swatch tone-${s.tone}${s.kind === "line" ? " is-line" : ""}`} aria-hidden="true" />
              {s.label}
            </li>
          ))}
        </ul>
      </figcaption>
      <table className="visually-hidden">
        <caption>{title}</caption>
        <thead>
          <tr>
            <th scope="col">{periodHeading}</th>
            {series.map((s) => (
              <th key={s.key} scope="col">
                {s.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {periods.map((period, i) => (
            <tr key={period}>
              <th scope="row">{label(period)}</th>
              {series.map((s) => (
                <td key={s.key}>{show(s, s.values[i] ?? null)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}

/** A small trend line for a table cell; the cell's text says what it shows. */
export function Sparkline({ values, tone = "blue" }: { values: number[]; tone?: Tone }) {
  if (values.length === 0) return null;
  const w = 96;
  const h = 28;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const step = values.length > 1 ? w / (values.length - 1) : 0;
  const point = (v: number, i: number) => `${(i * step).toFixed(1)},${(max === min ? h / 2 : h - 3 - ((v - min) / span) * (h - 6)).toFixed(1)}`;
  const last = values.length - 1;
  const [lx, ly] = point(values[last]!, last).split(",");
  return (
    <svg className={`sparkline tone-${tone}`} viewBox={`-3 0 ${w + 6} ${h}`} width={w} height={h} aria-hidden="true" focusable="false">
      <polyline points={values.map(point).join(" ")} />
      <circle cx={lx} cy={ly} r={2.5} />
    </svg>
  );
}

/** Horizontal bars for a short ranked list (e.g. rejection reasons). */
export function RankBars({ items, format }: { items: { key: string; label: string; value: number }[]; format: (n: number) => string }) {
  const max = Math.max(1, ...items.map((i) => i.value));
  return (
    <ul className="rank-bars">
      {items.map((item) => (
        <li key={item.key}>
          <span className="rank-label">{item.label}</span>
          <span className="rank-value">{format(item.value)}</span>
          <span className="rank-track" aria-hidden="true">
            <span className="rank-fill" style={{ inlineSize: `${(item.value / max) * 100}%` }} />
          </span>
        </li>
      ))}
    </ul>
  );
}
