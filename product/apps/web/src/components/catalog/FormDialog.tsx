"use client";

import { useTranslations } from "next-intl";
import { Fragment, useEffect, useId, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { Icon } from "../Icon";

export type FieldKind = "text" | "textarea" | "number" | "select" | "checkbox";
export type FormValues = Record<string, string | boolean>;
export type Mode = "create" | "edit";

export interface FieldDef {
  name: string;
  label: string;
  kind: FieldKind;
  hint?: string;
  required?: boolean;
  options?: { value: string; label: string }[];
  /** set once at creation; shown read-only when editing */
  createOnly?: boolean;
  /** an emptied input clears the value (sends null) when editing */
  nullable?: boolean;
  upper?: boolean;
  maxLength?: number;
  min?: number;
  max?: number;
  /** HTML pattern (whole value) for instant feedback; the service validates again */
  pattern?: string;
  /** a number with decimals (prices, limits): sent as text so no precision is lost */
  decimal?: boolean;
  /** heading shown above this field, starting a group of fields */
  section?: string;
  visible?: (values: FormValues, mode: Mode) => boolean;
}

export function isVisible(field: FieldDef, values: FormValues, mode: Mode): boolean {
  return field.visible ? field.visible(values, mode) : true;
}

/**
 * Turns form values into a request body. Creating sends every filled-in field; editing sends only what changed
 * (so immutable fields are never sent and an unchanged form is a no-op).
 */
export function toBody(fields: FieldDef[], values: FormValues, mode: Mode, initial: FormValues): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  for (const field of fields) {
    if (!isVisible(field, values, mode)) continue;
    if (mode === "edit" && field.createOnly) continue;
    const raw = values[field.name];
    if (mode === "edit" && raw === initial[field.name]) continue;
    if (field.kind === "checkbox") {
      body[field.name] = Boolean(raw);
      continue;
    }
    const text = typeof raw === "string" ? raw.trim() : "";
    if (text === "") {
      if (mode === "edit" && field.nullable) body[field.name] = null;
      continue;
    }
    const value = field.upper ? text.toUpperCase() : text;
    body[field.name] = field.kind === "number" && !field.decimal ? Number(value) : value;
  }
  return body;
}

export function useErrorMessage() {
  const t = useTranslations("catalog.errors");
  return (error: unknown): string => {
    const code = error instanceof ApiError ? error.code : "INTERNAL_ERROR";
    return t.has(code as never) ? t(code as never) : t("generic");
  };
}

interface Props {
  open: boolean;
  title: string;
  mode: Mode;
  fields: FieldDef[];
  initial: FormValues;
  onSubmit: (body: Record<string, unknown>) => Promise<void>;
  onClose: () => void;
  /** derive other values from a change (e.g. a store kind's default "allocatable") */
  adjust?: (changed: string, values: FormValues, mode: Mode) => FormValues;
  /** reshape the request body (e.g. nest several fields into one object) */
  transform?: (body: Record<string, unknown>, values: FormValues, mode: Mode) => Record<string, unknown>;
  /** content below the fields that depends on the values (e.g. a live preview) */
  extra?: (values: FormValues) => React.ReactNode;
}

/** Native modal dialog: focus is trapped and restored by the browser, Escape closes it. */
export function FormDialog({ open, title, mode, fields, initial, onSubmit, onClose, adjust, transform, extra }: Props) {
  const t = useTranslations("catalog.common");
  const message = useErrorMessage();
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [values, setValues] = useState<FormValues>(initial);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  // The dialog element is reused, so the form is remounted per opening to clear :user-invalid state.
  const [session, setSession] = useState(0);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open) {
      setValues(initial);
      setError(null);
      if (!dialog.open) {
        setSession((n) => n + 1);
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [open, initial]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const plain = toBody(fields, values, mode, initial);
    const body = transform ? transform(plain, values, mode) : plain;
    if (mode === "edit" && Object.keys(body).length === 0) {
      onClose();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await onSubmit(body);
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }

  const set = (name: string, value: string | boolean) =>
    setValues((prev) => {
      const next = { ...prev, [name]: value };
      return adjust ? adjust(name, next, mode) : next;
    });

  return (
    <dialog ref={ref} className="dialog" aria-labelledby={titleId} onClose={onClose}>
      <form key={session} className="dialog-form" onSubmit={(e) => void submit(e)} noValidate={false}>
        <div className="dialog-head">
          <h2 id={titleId} className="dialog-title">
            {title}
          </h2>
          <button type="button" className="icon-button" onClick={onClose} aria-label={t("close")}>
            <Icon name="close" />
          </button>
        </div>
        <div className="dialog-body">
          {error ? (
            <p className="banner banner-danger" role="alert">
              <Icon name="warning" size={20} />
              <span>{message(error)}</span>
            </p>
          ) : null}
          {fields
            .filter((f) => isVisible(f, values, mode))
            .map((field) => (
              <Fragment key={field.name}>
                {field.section ? <h3 className="section-title dialog-section">{field.section}</h3> : null}
                <Field
                  field={field}
                  value={values[field.name] ?? (field.kind === "checkbox" ? false : "")}
                  readOnly={mode === "edit" && Boolean(field.createOnly)}
                  onChange={(v) => set(field.name, v)}
                />
              </Fragment>
            ))}
          {extra?.(values)}
        </div>
        <div className="dialog-actions">
          <button type="button" className="button button-secondary" onClick={onClose}>
            {t("cancel")}
          </button>
          <button type="submit" className="button button-primary" disabled={busy} aria-busy={busy || undefined}>
            {busy ? t("saving") : t("save")}
          </button>
        </div>
      </form>
    </dialog>
  );
}

function Field({
  field,
  value,
  readOnly,
  onChange,
}: {
  field: FieldDef;
  value: string | boolean;
  readOnly: boolean;
  onChange: (value: string | boolean) => void;
}) {
  const id = useId();
  const hintId = field.hint ? `${id}-hint` : undefined;
  if (field.kind === "checkbox") {
    return (
      <div className="field field-check">
        <input
          id={id}
          type="checkbox"
          className="checkbox"
          checked={Boolean(value)}
          disabled={readOnly}
          aria-describedby={hintId}
          onChange={(e) => onChange(e.target.checked)}
        />
        <label htmlFor={id}>{field.label}</label>
        {field.hint ? (
          <p id={hintId} className="field-hint">
            {field.hint}
          </p>
        ) : null}
      </div>
    );
  }
  const common = {
    id,
    required: field.required && !readOnly,
    readOnly,
    "aria-describedby": hintId,
    value: String(value),
  };
  return (
    <div className="field">
      <label htmlFor={id} className="field-label">
        {field.label}
        {field.required && !readOnly ? <span aria-hidden="true"> *</span> : null}
      </label>
      {field.kind === "select" ? (
        <select {...common} className="select" disabled={readOnly} onChange={(e) => onChange(e.target.value)}>
          {field.required ? null : <option value="">—</option>}
          {(field.options ?? []).map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      ) : field.kind === "textarea" ? (
        <textarea {...common} className="input" rows={3} maxLength={field.maxLength} onChange={(e) => onChange(e.target.value)} />
      ) : (
        <input
          {...common}
          className={field.upper ? "input input-code" : "input"}
          type={field.kind === "number" ? "number" : "text"}
          inputMode={field.kind === "number" ? (field.decimal ? "decimal" : "numeric") : undefined}
          step={field.decimal ? "any" : undefined}
          min={field.min}
          max={field.max}
          maxLength={field.maxLength}
          pattern={field.pattern}
          autoComplete="off"
          spellCheck={field.upper ? false : undefined}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
      {field.hint ? (
        <p id={hintId} className="field-hint">
          {field.hint}
        </p>
      ) : null}
    </div>
  );
}
