"use client";

import { useLocale, useTranslations } from "next-intl";
import { useId, useMemo, useState } from "react";
import { LOCALE_INFO, LOCALES } from "@/lib/locales";
import { IDLE, LoadState, run, SaveStatus, type SaveState } from "./save";
import { useBranding, useDraft, type BrandingRecord } from "./useBranding";

type Regional = { default_locale: string; default_timezone: string };

const regionalOf = (record: BrandingRecord): Regional => ({
  default_locale: record.default_locale,
  default_timezone: record.default_timezone,
});

function zones(): string[] {
  try {
    return Intl.supportedValuesOf("timeZone");
  } catch {
    return [];
  }
}

function isZone(value: string): boolean {
  if (!value) return false;
  try {
    new Intl.DateTimeFormat("en", { timeZone: value });
    return true;
  } catch {
    return false;
  }
}

export function RegionalView() {
  const { record, loadError, reload, patch } = useBranding();
  if (!record) return <LoadState error={loadError} onRetry={reload} />;
  return <RegionalForm record={record} onSave={patch} />;
}

function RegionalForm({ record, onSave }: { record: BrandingRecord; onSave: (body: Record<string, unknown>) => Promise<BrandingRecord> }) {
  const t = useTranslations("settings");
  const locale = useLocale();
  const { draft, setDraft, reset } = useDraft(regionalOf(record), record.version);
  const [state, setState] = useState<SaveState>(IDLE);
  const ids = { locale: useId(), zone: useId(), zones: useId() };
  const options = useMemo(zones, []);
  const zone = draft.default_timezone.trim();
  const zoneOk = isZone(zone);
  const sample = zoneOk
    ? new Intl.DateTimeFormat(locale, { dateStyle: "full", timeStyle: "short", timeZone: zone }).format(new Date())
    : null;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!zoneOk) return;
    const body: Record<string, unknown> = {};
    if (draft.default_locale !== record.default_locale) body.default_locale = draft.default_locale;
    if (zone !== record.default_timezone) body.default_timezone = zone;
    await run(setState, async () => {
      if (Object.keys(body).length) reset(regionalOf(await onSave(body)));
    });
  }

  return (
    <form className="settings-section settings-narrow" aria-labelledby="regional-title" onSubmit={(e) => void submit(e)}>
      <h2 id="regional-title" className="section-title">
        {t("regional.title")}
      </h2>
      <SaveStatus state={state} />
      <div className="field">
        <label htmlFor={ids.locale} className="field-label">
          {t("regional.language")}
        </label>
        <select
          id={ids.locale}
          className="select"
          value={draft.default_locale}
          aria-describedby={`${ids.locale}-hint`}
          onChange={(e) => setDraft((d) => ({ ...d, default_locale: e.target.value }))}
        >
          {LOCALES.map((code) => (
            <option key={code} value={code} lang={code}>
              {LOCALE_INFO[code].nativeName}
            </option>
          ))}
        </select>
        <p id={`${ids.locale}-hint`} className="field-hint">
          {t("regional.languageHint")}
        </p>
      </div>
      <div className="field">
        <label htmlFor={ids.zone} className="field-label">
          {t("regional.timezone")}
        </label>
        <input
          id={ids.zone}
          className="input"
          dir="ltr"
          list={ids.zones}
          autoComplete="off"
          spellCheck={false}
          required
          maxLength={64}
          value={draft.default_timezone}
          aria-invalid={!zoneOk || undefined}
          aria-describedby={`${ids.zone}-hint`}
          onChange={(e) => setDraft((d) => ({ ...d, default_timezone: e.target.value }))}
        />
        <datalist id={ids.zones}>
          {options.map((name) => (
            <option key={name} value={name} />
          ))}
        </datalist>
        <p id={`${ids.zone}-hint`} className="field-hint">
          {zoneOk ? t("regional.timezoneSample", { sample: sample ?? "" }) : t("regional.timezoneInvalid")}
        </p>
      </div>
      <div className="form-actions">
        <button type="submit" className="button button-primary" disabled={!zoneOk || state.busy} aria-busy={state.busy || undefined}>
          {state.busy ? t("saving") : t("save")}
        </button>
      </div>
    </form>
  );
}
