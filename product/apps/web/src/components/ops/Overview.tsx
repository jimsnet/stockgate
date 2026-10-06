"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import type { Paged } from "@/lib/api";
import { useFacilityFilter } from "../FacilityScope";
import { useDates, useLoad } from "./data";
import type { Inspection, Issue, Transfer } from "./types";

interface Props {
  canQc: boolean;
  canApprove: boolean;
  canOperate: boolean;
}

function isoIn(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
}

/** Total of a list endpoint (one row fetched); null while loading or when the call failed. */
function useCount(path: string | null, query: Record<string, string | number>) {
  const facilities = useFacilityFilter();
  const { data, error } = useLoad<Paged<unknown>>(path, { ...query, facility_id: facilities, limit: 1 });
  return error ? null : (data?.total ?? null);
}

function Kpi({ label, value, href, tone }: { label: string; value: number | null; href: string; tone?: "warning" | "danger" }) {
  return (
    <Link href={href} className={`kpi${tone && value ? ` kpi-${tone}` : ""}`}>
      <span className="kpi-value" aria-busy={value === null || undefined}>
        {value ?? "–"}
      </span>
      <span className="kpi-label">{label}</span>
    </Link>
  );
}

export function OverviewView({ canQc, canApprove, canOperate }: Props) {
  const t = useTranslations("ops.overview");
  const today = isoIn(0);
  const openQc = useCount("workflow/v1/inspections", { status: "open" });
  const submitted = useCount("workflow/v1/issues", { status: "submitted" });
  const approved = useCount("workflow/v1/issues", { status: "approved" });
  const partial = useCount("workflow/v1/issues", { status: "partially_fulfilled" });
  const transfersToApprove = useCount("workflow/v1/transfers", { awaiting_approval: "true" });
  const inTransit = useCount("workflow/v1/transfers", { status: "in_transit" });
  const drafts = useCount(canOperate ? "workflow/v1/receipts" : null, { status: "draft" });
  const pendingStock = useCount("inventory/v1/stock", { qc_status: "pending" });
  const soon = useCount("inventory/v1/stock", { expires_before: isoIn(30) });
  const expired = useCount("inventory/v1/stock", { expires_before: today });
  const toPick = approved === null || partial === null ? null : approved + partial;

  return (
    <>
      <section aria-labelledby="kpi-title">
        <h2 id="kpi-title" className="visually-hidden">
          {t("figures")}
        </h2>
        <div className="kpi-grid">
          <Kpi label={t("openQc")} value={openQc} href="/app/qc" />
          <Kpi label={t("pendingStock")} value={pendingStock} href="/app/inventory" />
          <Kpi label={t("awaitingApproval")} value={submitted} href="/app/consumption" />
          <Kpi label={t("toPick")} value={toPick} href="/app/consumption" />
          <Kpi label={t("transfersAwaitingApproval")} value={transfersToApprove} href="/app/transfers" />
          <Kpi label={t("inTransit")} value={inTransit} href="/app/transfers" />
          {canOperate ? <Kpi label={t("draftReceipts")} value={drafts} href="/app/inbound" /> : null}
          <Kpi label={t("expiringSoon")} value={soon === null || expired === null ? null : soon - expired} href="/app/inventory" tone="warning" />
          <Kpi label={t("expired")} value={expired} href="/app/inventory" tone="danger" />
        </div>
      </section>
      <section className="settings-section" aria-labelledby="queue-title">
        <h2 id="queue-title" className="section-title">
          {t("queue")}
        </h2>
        <div className="queue-grid">
          {canApprove ? (
            <>
              <Queue<Issue> title={t("approveIssues")} path="workflow/v1/issues" query={{ status: "submitted" }} href={(d) => `/app/consumption/${d.id}`} meta={(d) => d.facility_code} />
              <Queue<Transfer> title={t("approveTransfers")} path="workflow/v1/transfers" query={{ awaiting_approval: true }} href={(d) => `/app/transfers/${d.id}`} meta={(d) => d.route_code} />
            </>
          ) : null}
          {canQc ? (
            <Queue<Inspection>
              title={t("inspect")}
              path="workflow/v1/inspections"
              query={{ status: "open" }}
              href={(d) => `/app/qc/${d.id}`}
              meta={(d) => t("decidedOf", { decided: d.decided_count, total: d.line_count })}
            />
          ) : null}
          {canOperate ? (
            <>
              <Queue<Issue> title={t("pick")} path="workflow/v1/issues" query={{ status: "approved" }} href={(d) => `/app/consumption/${d.id}`} meta={(d) => d.facility_code} />
              <Queue<Transfer> title={t("receive")} path="workflow/v1/transfers" query={{ status: "in_transit" }} href={(d) => `/app/transfers/${d.id}`} meta={(d) => d.route_code} />
            </>
          ) : null}
        </div>
      </section>
    </>
  );
}

function Queue<T extends { id: string; number: string; created_at: string }>({
  title,
  path,
  query,
  href,
  meta,
}: {
  title: string;
  path: string;
  query: Record<string, string | boolean>;
  href: (d: T) => string;
  meta: (d: T) => string;
}) {
  const t = useTranslations("ops.overview");
  const dates = useDates();
  const facilities = useFacilityFilter();
  const { data, error } = useLoad<Paged<T>>(path, { ...query, facility_id: facilities, limit: 5 });
  return (
    <div className="queue">
      <h3 className="queue-title">
        {title}
        {data ? <span className="badge badge-muted">{data.total}</span> : null}
      </h3>
      {error ? (
        <p className="field-hint">{t("unavailable")}</p>
      ) : !data ? (
        <p className="field-hint">…</p>
      ) : data.items.length === 0 ? (
        <p className="field-hint">{t("nothing")}</p>
      ) : (
        <ul className="queue-list">
          {data.items.map((d) => (
            <li key={d.id}>
              <Link href={href(d)} className="link code">
                {d.number}
              </Link>
              <span className="cell-meta">
                {meta(d)} · {dates.dateTime(d.created_at)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
