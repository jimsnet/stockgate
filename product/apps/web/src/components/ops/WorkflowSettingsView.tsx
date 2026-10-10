"use client";

import { useTranslations } from "next-intl";
import { Fragment, useEffect, useId, useState } from "react";
import { api } from "@/lib/api";
import { useDates, useLoad } from "./data";
import type { WorkflowSettings } from "./types";
import { ErrorBanner, Loading } from "./ui";

const EMAILS = ["email_approvals", "email_qc", "email_outcomes", "email_qc_failures"] as const;
type Switch = "require_issue_approval" | "allow_self_approval" | "qc_by_other_user" | (typeof EMAILS)[number];
type Values = Pick<WorkflowSettings, Switch | "reservation_hold_days">;

const valuesOf = (s: WorkflowSettings): Values => ({
  require_issue_approval: s.require_issue_approval,
  allow_self_approval: s.allow_self_approval,
  qc_by_other_user: s.qc_by_other_user,
  reservation_hold_days: s.reservation_hold_days,
  email_approvals: s.email_approvals,
  email_qc: s.email_qc,
  email_outcomes: s.email_outcomes,
  email_qc_failures: s.email_qc_failures,
});

/** The tenant's workflow controls. The safe defaults are explained, and loosening one is called out. */
export function WorkflowSettingsView() {
  const t = useTranslations("ops.settings");
  const dates = useDates();
  const { data, setData, error, reload } = useLoad<WorkflowSettings>("workflow/v1/settings");
  const [values, setValues] = useState<Values | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const ids = { approval: useId(), self: useId(), qc: useId(), hold: useId(), emails: useId() };

  useEffect(() => {
    if (data) setValues(valuesOf(data));
  }, [data]);

  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data || !values) return <Loading />;

  const holdOk = Number.isInteger(values.reservation_hold_days) && values.reservation_hold_days >= 0 && values.reservation_hold_days <= 365;
  const dirty = JSON.stringify(values) !== JSON.stringify(valuesOf(data));
  const loosened = values.allow_self_approval || !values.qc_by_other_user || !values.require_issue_approval;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!values || !data) return;
    setBusy(true);
    setSaved(false);
    setSaveError(null);
    try {
      const next = await api<WorkflowSettings>("workflow/v1/settings", { method: "PUT", body: values, version: data.version });
      setData(next);
      setSaved(true);
    } catch (failure) {
      setSaveError(failure);
    } finally {
      setBusy(false);
    }
  }

  const check = (id: string, name: Switch) => (
    <div className="field field-check">
      <input
        id={id}
        type="checkbox"
        className="checkbox"
        checked={values[name]}
        aria-describedby={`${id}-hint`}
        onChange={(e) => setValues({ ...values, [name]: e.target.checked })}
      />
      <label htmlFor={id}>{t(`${name}.label`)}</label>
      <p id={`${id}-hint`} className="field-hint">
        {t(`${name}.hint`)}
      </p>
    </div>
  );

  return (
    <form className="settings-section settings-narrow" aria-labelledby="wf-title" onSubmit={(e) => void submit(e)}>
      <h2 id="wf-title" className="section-title">
        {t("title")}
      </h2>
      <p className="field-hint">{t("intro")}</p>
      <div aria-live="polite" className="live">
        {saved ? (
          <p className="banner banner-info" role="status">
            {t("saved")}
          </p>
        ) : null}
        <ErrorBanner error={saveError} />
      </div>
      {check(ids.approval, "require_issue_approval")}
      {check(ids.self, "allow_self_approval")}
      {check(ids.qc, "qc_by_other_user")}
      <div className="field">
        <label htmlFor={ids.hold} className="field-label">
          {t("reservation_hold_days.label")}
        </label>
        <input
          id={ids.hold}
          type="number"
          className="input"
          min={0}
          max={365}
          required
          value={values.reservation_hold_days}
          aria-invalid={!holdOk || undefined}
          aria-describedby={`${ids.hold}-hint`}
          onChange={(e) => setValues({ ...values, reservation_hold_days: e.target.value === "" ? -1 : Number(e.target.value) })}
        />
        <p id={`${ids.hold}-hint`} className="field-hint">
          {t("reservation_hold_days.hint")}
        </p>
      </div>
      <fieldset className="fieldset" aria-describedby={`${ids.emails}-hint`}>
        <legend className="field-label">{t("emails.title")}</legend>
        <p id={`${ids.emails}-hint`} className="field-hint">
          {t("emails.hint")}
        </p>
        {EMAILS.map((name) => (
          <Fragment key={name}>{check(`${ids.emails}-${name}`, name)}</Fragment>
        ))}
      </fieldset>
      {loosened ? (
        <p className="banner banner-warning" role="note">
          {t("loosened")}
        </p>
      ) : null}
      {data.updated_at ? <p className="field-hint">{t("lastChanged", { when: dates.dateTime(data.updated_at) })}</p> : null}
      <div className="form-actions">
        <button type="submit" className="button button-primary" disabled={busy || !dirty || !holdOk} aria-busy={busy || undefined}>
          {busy ? t("saving") : t("save")}
        </button>
      </div>
    </form>
  );
}
