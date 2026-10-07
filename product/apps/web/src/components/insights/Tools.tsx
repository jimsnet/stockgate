"use client";

import { useFormatter, useTranslations } from "next-intl";
import { useCallback, useId } from "react";
import type { Bucket } from "./types";

export interface Range {
  from: string;
  to: string;
  bucket: Bucket;
}

const BUCKETS: Bucket[] = ["day", "week", "month"];

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function preset(id: "30d" | "90d" | "12m", now = new Date()): Range {
  const to = iso(now);
  if (id === "12m") return { from: iso(new Date(now.getFullYear(), now.getMonth() - 11, 1)), to, bucket: "month" };
  const days = id === "30d" ? 30 : 90;
  return { from: iso(new Date(now.getFullYear(), now.getMonth(), now.getDate() - days + 1)), to, bucket: id === "30d" ? "day" : "week" };
}

export const PRESETS = ["30d", "90d", "12m"] as const;
export const defaultRange = (): Range => preset("90d");

/** What the range picker sends to the insight endpoints. */
export function rangeQuery(range: Range) {
  return { from: range.from || undefined, to: range.to || undefined, bucket: range.bucket };
}

export function RangeTools({ range, onChange }: { range: Range; onChange: (r: Range) => void }) {
  const t = useTranslations("ops.insights");
  const ids = { from: useId(), to: useId() };
  const active = PRESETS.find((p) => {
    const r = preset(p);
    return r.from === range.from && r.to === range.to && r.bucket === range.bucket;
  });
  return (
    <div className="report-tools">
      <div className="field">
        <span className="field-label">{t("range")}</span>
        <div className="segmented" role="radiogroup" aria-label={t("range")}>
          {PRESETS.map((p) => (
            <button
              key={p}
              type="button"
              role="radio"
              aria-checked={active === p}
              className={`button button-small ${active === p ? "button-primary" : "button-secondary"}`}
              onClick={() => onChange(preset(p))}
            >
              {t(`presets.${p}`)}
            </button>
          ))}
        </div>
      </div>
      <div className="field">
        <label htmlFor={ids.from} className="field-label">
          {t("from")}
        </label>
        <input id={ids.from} type="date" className="input" value={range.from} max={range.to || undefined} onChange={(e) => onChange({ ...range, from: e.target.value })} />
      </div>
      <div className="field">
        <label htmlFor={ids.to} className="field-label">
          {t("to")}
        </label>
        <input id={ids.to} type="date" className="input" value={range.to} min={range.from || undefined} onChange={(e) => onChange({ ...range, to: e.target.value })} />
      </div>
      <div className="field">
        <span className="field-label">{t("bucket")}</span>
        <div className="segmented" role="radiogroup" aria-label={t("bucket")}>
          {BUCKETS.map((b) => (
            <button
              key={b}
              type="button"
              role="radio"
              aria-checked={range.bucket === b}
              className={`button button-small ${range.bucket === b ? "button-primary" : "button-secondary"}`}
              onClick={() => onChange({ ...range, bucket: b })}
            >
              {t(`buckets.${b}`)}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

/** A key figure; `tone` marks one that needs attention. */
export function Stat({ label, value, hint, tone }: { label: string; value: React.ReactNode; hint?: string; tone?: "warning" | "danger" }) {
  return (
    <div className={`kpi kpi-static${tone ? ` kpi-${tone}` : ""}`}>
      <span className="kpi-value">{value}</span>
      <span className="kpi-label">{label}</span>
      {hint ? <span className="cell-meta">{hint}</span> : null}
    </div>
  );
}

export function useFigures() {
  const format = useFormatter();
  return {
    count: useCallback((n: number) => format.number(n, { maximumFractionDigits: 0 }), [format]),
    percent: useCallback((n: number | null) => (n === null ? "—" : `${format.number(n, { maximumFractionDigits: 1 })}%`), [format]),
    number: useCallback((n: number) => format.number(n, { maximumFractionDigits: 2, notation: Math.abs(n) >= 100_000 ? "compact" : "standard" }), [format]),
  };
}
