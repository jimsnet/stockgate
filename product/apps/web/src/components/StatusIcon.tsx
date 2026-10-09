import { Icon } from "./Icon";

type Tone = "ok" | "danger" | "warning" | "primary" | "muted";

const LOOK: Record<string, [icon: string, tone: Tone]> = {
  draft: ["status-draft", "muted"],
  open: ["status-open", "primary"],
  submitted: ["status-waiting", "warning"],
  pending: ["status-waiting", "warning"],
  approved: ["status-approved", "primary"],
  partially_fulfilled: ["status-partial", "primary"],
  partial: ["status-partial", "warning"],
  in_transit: ["status-transit", "primary"],
  posted: ["status-done", "ok"],
  completed: ["status-done", "ok"],
  fulfilled: ["status-done", "ok"],
  received: ["status-done", "ok"],
  passed: ["status-done", "ok"],
  released: ["status-done", "ok"],
  active: ["status-done", "ok"],
  inactive: ["deactivate", "muted"],
  closed: ["status-closed", "muted"],
  expired: ["status-expired", "danger"],
  cancelled: ["status-rejected", "muted"],
  failed: ["status-rejected", "danger"],
  rejected: ["status-rejected", "danger"],
  // orders, bills, invoices
  sent: ["status-transit", "primary"],
  partially_received: ["status-partial", "primary"],
  short_closed: ["status-closed", "muted"],
  matched: ["status-approved", "primary"],
  exception: ["warning", "warning"],
  issued: ["status-approved", "primary"],
  partially_paid: ["status-partial", "primary"],
  paid: ["status-done", "ok"],
  confirmed: ["status-approved", "primary"],
  in_progress: ["status-open", "primary"],
  ready: ["status-approved", "primary"],
  partially_dispatched: ["status-partial", "primary"],
  dispatched: ["status-transit", "primary"],
  invoiced: ["status-done", "ok"],
};

/** Statuses that wait for another service; shown as busy. */
const BUSY = new Set(["posting", "reserving", "fulfilling", "releasing", "shipping", "receiving"]);

/**
 * A status as a coloured icon; the label is its accessible name and shows on hover or keyboard focus.
 * `status` picks the icon, `label` is the translated text.
 */
export function StatusIcon({ status, label }: { status: string; label: string }) {
  const [icon, tone] = BUSY.has(status) ? ["status-busy", "primary"] : (LOOK[status] ?? ["status-open", "muted"]);
  return (
    <span className={`status-icon status-${tone} has-tip`} data-tip={label} role="img" aria-label={label} tabIndex={0}>
      <Icon name={icon} size={20} />
    </span>
  );
}
