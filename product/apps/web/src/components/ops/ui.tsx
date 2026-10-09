"use client";

import { useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState } from "react";
import { api, type Paged } from "@/lib/api";
import { Icon } from "../Icon";
import { PersonName } from "../PersonName";
import { StatusIcon } from "../StatusIcon";
export { Pager } from "../table/DataTable";
import { useOpsError } from "./data";
import { WAITING } from "./types";

const TONE: Record<string, string> = {
  draft: "muted",
  open: "primary",
  submitted: "primary",
  approved: "primary",
  in_transit: "primary",
  partially_fulfilled: "primary",
  posted: "ok",
  completed: "ok",
  fulfilled: "ok",
  received: "ok",
  active: "ok",
  inactive: "muted",
  closed: "muted",
  expired: "muted",
  cancelled: "muted",
  rejected: "danger",
  sent: "primary",
  partially_received: "primary",
  short_closed: "muted",
  matched: "primary",
  exception: "warning",
  issued: "primary",
  partially_paid: "primary",
  paid: "ok",
  confirmed: "primary",
  in_progress: "primary",
  ready: "primary",
  partially_dispatched: "primary",
  dispatched: "primary",
  invoiced: "ok",
};

export function DocStatus({ status }: { status: string }) {
  const t = useTranslations("ops.status");
  const tone = WAITING.has(status) ? "primary" : (TONE[status] ?? "muted");
  return (
    <span className={`badge badge-${tone}`}>
      {t.has(status as never) ? t(status as never) : status}
      {WAITING.has(status) ? "…" : null}
    </span>
  );
}

/** A document status in a table cell: an icon, the label on hover. */
export function StatusCell({ status }: { status: string }) {
  const t = useTranslations("ops.status");
  return <StatusIcon status={status} label={t.has(status as never) ? t(status as never) : status} />;
}

export function ErrorBanner({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const t = useTranslations("catalog.common");
  const message = useOpsError();
  if (!error) return null;
  return (
    <div className="banner banner-danger" role="alert">
      <Icon name="warning" size={20} />
      <span>{message(error)}</span>
      {onRetry ? (
        <button type="button" className="button button-secondary" onClick={onRetry}>
          {t("retry")}
        </button>
      ) : null}
    </div>
  );
}

export function Loading() {
  const t = useTranslations("catalog.common");
  return (
    <p className="loading" role="status" aria-busy="true">
      {t("loading")}
    </p>
  );
}

export function Empty({ title, body, children }: { title: string; body: string; children?: React.ReactNode }) {
  return (
    <div className="empty-state">
      <div className="empty-icon">
        <Icon name="empty" size={32} />
      </div>
      <h2 className="empty-title">{title}</h2>
      <p className="empty-body">{body}</p>
      {children}
    </div>
  );
}

/** Who did something on a workflow document: their name, or the system task that did it. */
export function Person({ id }: { id: string | null | undefined }) {
  const t = useTranslations("ops.doc");
  if (id?.startsWith("system:")) return <>{t("systemActor")}</>;
  return <PersonName service="workflow" id={id} />;
}

/** A person and when they acted, as one fact. */
export function ActedBy({ id, at, date }: { id: string | null | undefined; at?: string | null; date: (v: string | null) => string }) {
  if (!id) return <>{date(at ?? null)}</>;
  return (
    <span>
      <Person id={id} />
      {at ? ` · ${date(at)}` : null}
    </span>
  );
}

/** Label/value pairs (document headers). */
export function Facts({ items }: { items: [string, React.ReactNode][] }) {
  return (
    <dl className="facts">
      {items.map(([label, value]) => (
        <div key={label} className="fact">
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

interface ConfirmProps {
  label: string;
  title: string;
  body: string;
  confirmLabel?: string;
  danger?: boolean;
  disabled?: boolean;
  busy?: boolean;
  onConfirm: () => void | Promise<unknown>;
  className?: string;
}

/** A button that asks first (native modal: focus trap, Escape closes, focus returns to the button). */
export function ConfirmButton({ label, title, body, confirmLabel, danger, disabled, busy, onConfirm, className }: ConfirmProps) {
  const t = useTranslations("catalog.common");
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  return (
    <>
      <button
        type="button"
        className={className ?? `button ${danger ? "button-secondary" : "button-primary"}`}
        disabled={disabled || busy}
        aria-busy={busy || undefined}
        onClick={() => ref.current?.showModal()}
      >
        {label}
      </button>
      <dialog ref={ref} className="dialog" aria-labelledby={titleId}>
        <div className="dialog-form">
          <div className="dialog-head">
            <h2 id={titleId} className="dialog-title">
              {title}
            </h2>
          </div>
          <div className="dialog-body">
            <p>{body}</p>
          </div>
          <div className="dialog-actions">
            <button type="button" className="button button-secondary" onClick={() => ref.current?.close()}>
              {t("cancel")}
            </button>
            <button
              type="button"
              className={`button ${danger ? "button-danger" : "button-primary"}`}
              onClick={() => {
                ref.current?.close();
                void onConfirm();
              }}
            >
              {confirmLabel ?? label}
            </button>
          </div>
        </div>
      </dialog>
    </>
  );
}

export interface Option {
  id: string;
  label: string;
  meta?: string;
}

interface PickerProps {
  label: string;
  /** current choice (shown when the input is not focused) */
  value: Option | null;
  onChange: (option: Option | null) => void;
  /** service path searched with ?q= (active records only) */
  resource: string;
  toOption: (row: never) => Option;
  /** extra search parameters (e.g. a type filter); keep the object stable between renders */
  query?: Record<string, string | readonly string[]>;
  required?: boolean;
  disabled?: boolean;
  hint?: string;
  className?: string;
}

/**
 * Type-to-search select for long lists (SKUs, facilities). Arrow keys move, Enter picks, Escape closes; the
 * list is an ARIA listbox owned by the input (combobox pattern).
 */
export function Picker({ label, value, onChange, resource, toOption, query, required, disabled, hint, className }: PickerProps) {
  const id = useId();
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [options, setOptions] = useState<Option[]>([]);
  const [active, setActive] = useState(0);
  const [resolved, setResolved] = useState<Option | null>(null);
  const valueId = value?.id;
  const needsLookup = value !== null && !value.meta;

  // Saved documents carry only an id and a code; show the same "code · name" as a fresh pick.
  useEffect(() => {
    if (!valueId || !needsLookup) return;
    const controller = new AbortController();
    api<never>(`${resource}/${valueId}`, { signal: controller.signal })
      .then((row) => setResolved(toOption(row)))
      .catch(() => undefined);
    return () => controller.abort();
  }, [valueId, needsLookup, resource, toOption]);
  const shown = needsLookup && resolved?.id === valueId ? resolved : value;

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api<Paged<never>>(resource, { query: { ...query, q: text.trim(), status: "active", limit: 20 }, signal: controller.signal })
        .then((p) => {
          setOptions(p.items.map(toOption));
          setActive(0);
        })
        .catch(() => undefined);
    }, 200);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [text, open, resource, toOption, query]);

  function pick(option: Option) {
    onChange(option);
    setText("");
    setOpen(false);
  }

  return (
    <div className={`field picker${className ? ` ${className}` : ""}`}>
      <label htmlFor={id} className="field-label">
        {label}
        {required ? <span aria-hidden="true"> *</span> : null}
      </label>
      <input
        id={id}
        className="input"
        role="combobox"
        aria-expanded={open}
        aria-controls={`${id}-list`}
        aria-autocomplete="list"
        aria-activedescendant={open && options[active] ? `${id}-${active}` : undefined}
        aria-describedby={hint ? `${id}-hint` : undefined}
        autoComplete="off"
        spellCheck={false}
        disabled={disabled}
        required={required && value === null}
        value={open ? text : shown ? `${shown.label}${shown.meta ? ` · ${shown.meta}` : ""}` : ""}
        onFocus={() => {
          setText("");
          setOpen(true);
        }}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setActive((n) => Math.min(n + 1, options.length - 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((n) => Math.max(n - 1, 0));
          } else if (e.key === "Enter" && open && options[active]) {
            e.preventDefault();
            pick(options[active]);
          } else if (e.key === "Escape") {
            setOpen(false);
          }
        }}
      />
      {open && options.length > 0 ? (
        <ul id={`${id}-list`} role="listbox" className="picker-list">
          {options.map((o, n) => (
            <li
              key={o.id}
              id={`${id}-${n}`}
              role="option"
              aria-selected={n === active}
              className="picker-option"
              onMouseDown={(e) => {
                e.preventDefault();
                pick(o);
              }}
            >
              <span className="code">{o.label}</span>
              {o.meta ? <span className="cell-meta">{o.meta}</span> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {hint ? (
        <p id={`${id}-hint`} className="field-hint">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

export const skuOption = (row: never): Option => {
  const s = row as { id: string; sku_code: string; name: string; tracking_mode: string; base_uom_code: string };
  return { id: s.id, label: s.sku_code, meta: s.name };
};

export const facilityOption = (row: never): Option => {
  const f = row as { id: string; code: string; name: string };
  return { id: f.id, label: f.code, meta: f.name };
};

export const supplierOption = (row: never): Option => {
  const s = row as { id: string; code: string; name: string };
  return { id: s.id, label: s.code, meta: s.name };
};

export function TextField({
  label,
  value,
  onChange,
  max,
  hint,
  code,
  required,
  wide,
  type = "text",
  className,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  max?: number;
  hint?: string;
  code?: boolean;
  required?: boolean;
  /** a row of its own in a line card */
  wide?: boolean;
  type?: "text" | "date" | "number";
  className?: string;
}) {
  const id = useId();
  return (
    <div className={["field", wide ? "field-row" : "", className ?? ""].filter(Boolean).join(" ")}>
      <label htmlFor={id} className="field-label">
        {label}
        {required ? <span aria-hidden="true"> *</span> : null}
      </label>
      <input
        id={id}
        type={type}
        className={code ? "input input-code" : "input"}
        value={value}
        maxLength={type === "text" ? max : undefined}
        max={type === "number" ? max : undefined}
        min={type === "number" ? 1 : undefined}
        required={required}
        autoComplete="off"
        spellCheck={code ? false : undefined}
        aria-describedby={hint ? `${id}-hint` : undefined}
        onChange={(e) => onChange(e.target.value)}
      />
      {hint ? (
        <p id={`${id}-hint`} className="field-hint">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

/** Select of active stores (a short list); "" = the tenant's default store / any. */
export function StoreSelect({
  label,
  value,
  onChange,
  stores,
  emptyLabel,
  disabled,
}: {
  label: string;
  value: string;
  onChange: (id: string) => void;
  stores: { id: string; code: string; name: string }[];
  emptyLabel?: string;
  disabled?: boolean;
}) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id} className="field-label">
        {label}
        {emptyLabel ? null : <span aria-hidden="true"> *</span>}
      </label>
      <select id={id} className="select" value={value} disabled={disabled} required={!emptyLabel} onChange={(e) => onChange(e.target.value)}>
        <option value="">{emptyLabel ?? "—"}</option>
        {stores.map((s) => (
          <option key={s.id} value={s.id}>
            {s.code} · {s.name}
          </option>
        ))}
      </select>
    </div>
  );
}
